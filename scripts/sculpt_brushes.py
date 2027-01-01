"""Code brushes for sculpting a character without mouse strokes (Blender 5.x + numpy).

Copy this file beside a character's own sculpt script. The character script
describes the person; this file only knows how to push surfaces around.
Units are metres. Characters face -Y with Z up. +X is the character's left.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise
from mathutils.bvhtree import BVHTree


# --- numbers -----------------------------------------------------------------
def smoothstep(low, high, value):
    amount = np.clip((np.asarray(value, dtype=float) - low) / (high - low), 0, 1)
    return amount * amount * (3 - 2 * amount)


def falloff(distance, radius):
    """1 at the centre, 0 at the radius, flat at both ends."""
    return np.clip(1 - (distance / radius) ** 2, 0, 1) ** 2


def table(rows, column, at):
    """Read a smooth-enough profile from rows of (key, value, value...)."""
    ordered = sorted(rows)
    return np.interp(at, [row[0] for row in ordered], [row[column] for row in ordered])


def soft_noise(points, scale, seed=0):
    """Smooth noise in about -1..1; scale is the size of one bump in metres."""
    shifted = np.asarray(points, dtype=float) / scale + np.array([17.3, 5.1, 9.7]) * (seed + 1)
    return np.array([noise.noise(point) for point in shifted.tolist()]) * 1.6


# --- reading and writing meshes ------------------------------------------------
def read_points(thing):
    points = np.empty(len(thing.data.vertices) * 3)
    thing.data.vertices.foreach_get("co", points)
    return points.reshape(-1, 3)


def read_normals(thing):
    normals = np.empty(len(thing.data.vertices) * 3)
    thing.data.vertex_normals.foreach_get("vector", normals)
    return normals.reshape(-1, 3)


def write_points(thing, points):
    thing.data.vertices.foreach_set("co", np.asarray(points, dtype=float).ravel())
    thing.data.update()


def mirrored(point):
    return np.array([-point[0], point[1], point[2]], dtype=float)


# --- brushes -------------------------------------------------------------------
def grab(points, center, radius, move, both_sides=True):
    """Pull a soft region. Radius may be one number or (x, y, z) for an ellipsoid."""
    size = np.broadcast_to(np.asarray(radius, dtype=float), 3)
    sides = [(np.array(center, dtype=float), np.array(move, dtype=float))]
    if both_sides:
        sides.append((mirrored(center), mirrored(move)))
    pull = [falloff(np.linalg.norm((points - c) / size, axis=1), 1.0) for c, _ in sides]
    # Where two mirrored brushes meet, share the pull so the midline is not moved twice.
    share = np.maximum(1.0, sum(pull)) if both_sides else 1.0
    return points + sum((p / share)[:, None] * m for p, (_, m) in zip(pull, sides))


def inflate(points, normals, center, radius, amount, both_sides=True):
    size = np.broadcast_to(np.asarray(radius, dtype=float), 3)
    pull = falloff(np.linalg.norm((points - np.array(center)) / size, axis=1), 1.0)
    if both_sides:
        other = falloff(np.linalg.norm((points - mirrored(center)) / size, axis=1), 1.0)
        pull = np.maximum(pull, other)
    return points + normals * (pull * amount)[:, None]


def distance_to_path(points, path):
    """Nearest distance to a bent line and how far along it (0..1) that is."""
    path = np.asarray(path, dtype=float)
    best = np.full(len(points), np.inf)
    along = np.zeros(len(points))
    for index in range(len(path) - 1):
        start, step = path[index], path[index + 1] - path[index]
        part = np.clip((points - start) @ step / max(step @ step, 1e-12), 0, 1)
        distance = np.linalg.norm(points - start - part[:, None] * step, axis=1)
        nearer = distance < best
        best[nearer] = distance[nearer]
        along[nearer] = (index + part[nearer]) / (len(path) - 1)
    return best, along


def crease(points, normals, path, width, depth, both_sides=False, lip=0.45):
    """Press a groove (positive depth) with raised lips, fading out at both ends.
    Negative depth raises a fold ridge instead."""
    paths = [np.asarray(path, dtype=float)]
    if both_sides:
        paths.append(paths[0] * [-1, 1, 1])
    for each in paths:
        distance, along = distance_to_path(points, each)
        ends = smoothstep(0, 0.22, along) * smoothstep(0, 0.22, 1 - along)
        ratio = distance / width
        profile = np.exp(-ratio ** 2 * 2.2) - lip * np.exp(-((ratio - 1.35) ** 2) * 3.0)
        points = points - normals * (profile * ends * depth)[:, None]
    return points


def relax(thing, points, passes, mask=None, strength=0.5):
    """Average each vertex with its neighbours, optionally only where mask is high."""
    edges = np.empty(len(thing.data.edges) * 2, dtype=int)
    thing.data.edges.foreach_get("vertices", edges)
    first, second = edges.reshape(-1, 2).T
    count = np.bincount(np.concatenate([first, second]), minlength=len(points)).clip(1)
    weight = strength if mask is None else (strength * mask)[:, None]
    for _ in range(passes):
        total = np.zeros_like(points)
        for axis in range(3):
            total[:, axis] = (np.bincount(first, points[second, axis], len(points))
                              + np.bincount(second, points[first, axis], len(points)))
        points = points + (total / count[:, None] - points) * weight
    return points


# --- remembering the coarse mesh ---------------------------------------------------
# Every vertex made on purpose is tagged with its piece and its place in that piece.
# Subdividing and joining keep the tags, so lighter() can read a planned low mesh
# back out of the finished sculpt instead of guessing one by decimation.
PIECES = {}


def remember(thing, grid=None):
    """grid is (rows, columns, closed, shells) for sheets and lofts, None for body parts."""
    identity = len(PIECES) + 1
    count = len(thing.data.vertices)
    PIECES[identity] = {"grid": grid, "faces": [tuple(p.vertices) for p in thing.data.polygons]}
    write_tag(thing, "piece", np.full(count, identity))
    write_tag(thing, "place", np.arange(1, count + 1))


def write_tag(thing, name, values):
    layer = thing.data.attributes.get(name) or thing.data.attributes.new(name, "INT", "POINT")
    layer.data.foreach_set("value", np.asarray(values, dtype=np.int32))


def read_tag(thing, name):
    values = np.zeros(len(thing.data.vertices), dtype=np.int32)
    if name in thing.data.attributes:
        thing.data.attributes[name].data.foreach_get("value", values)
    return values


def kept_lines(count, choice, closed):
    """Which grid lines survive: a step, or an explicit list."""
    if not isinstance(choice, int):
        return list(choice)
    lines = list(range(0, count, choice))
    if not closed and lines[-1] != count - 1:
        lines.append(count - 1)
    return lines


def light_piece(info, choice):
    """(places to keep, faces between them) for one tagged piece."""
    if info["grid"] is None:
        used = sorted({v for face in info["faces"] for v in face})
        order = {v: i for i, v in enumerate(used)}
        return used, [tuple(order[v] for v in face) for face in info["faces"]]
    rows, columns, closed, shells = info["grid"]
    kept_rows = kept_lines(rows, choice[0], False)
    kept_columns = kept_lines(columns, choice[1], closed)
    places, faces, wide, tall = [], [], len(kept_columns), len(kept_rows)
    for shell in range(shells):
        start = len(places)
        places += [shell * rows * columns + row * columns + column for row in kept_rows for column in kept_columns]
        around = grid_faces(tall, wide, closed)
        faces += [tuple(start + v for v in (face if shell == 0 else face[::-1])) for face in around]
    size = wide * tall
    if shells == 2 and closed:                                     # a rim at each end and no sides
        rim = [(c, (c + 1) % wide) for c in range(wide)]
        rim += [(size - wide + b, size - wide + a) for a, b in rim]
        faces += [(b, a, a + size, b + size) for a, b in rim]
    elif shells == 2:
        rim = ([(c, c + 1) for c in range(wide - 1)] + [(r * wide + wide - 1, (r + 1) * wide + wide - 1) for r in range(tall - 1)]
               + [(size - 1 - c, size - 2 - c) for c in range(wide - 1)] + [((r + 1) * wide, r * wide) for r in range(tall - 1)])
        faces += [(b, a, a + size, b + size) for a, b in rim]
    else:
        faces += [tuple(range(wide))[::-1], tuple(range(size - wide, size))]
    return places, faces


def lighter(source, name, choices=(), smooth=0):
    """Low mesh from a sculpted part. choices holds one (rows, columns) per piece."""
    points = relax(source, read_points(source), smooth) if smooth else read_points(source)
    piece, place = read_tag(source, "piece"), read_tag(source, "place")
    tagged = np.flatnonzero(place > 0)
    where = {(piece[v], place[v] - 1): v for v in tagged}
    identities = sorted(set(piece[tagged].tolist()))
    sources, faces, made_from_grid = [], [], True
    for number, identity in enumerate(identities):
        info = PIECES[identity]
        made_from_grid &= info["grid"] is not None
        choice = choices[min(number, len(choices) - 1)] if choices else (1, 1)
        places, piece_faces = light_piece(info, choice)
        start = len(sources)
        sources += [where[identity, p] for p in places]
        faces += [tuple(start + v for v in face) for face in piece_faces]
    low = make_mesh(name, points[sources], faces, tag=False)
    if made_from_grid:
        fix_normals(low)
    bpy.context.view_layer.update()
    low.matrix_world = source.matrix_world
    copy_weights(source, sources, low)
    if "Paint" in source.data.color_attributes:
        rgba = np.empty(len(source.data.vertices) * 4)
        source.data.color_attributes["Paint"].data.foreach_get("color", rgba)
        paint(low, rgba.reshape(-1, 4)[sources, :3])
    low.data.materials.append(source.data.materials[0])
    return low


def copy_weights(source, sources, low, most=4):
    """Same weights as the sculpt, strongest four bones, summing to one."""
    names = [group.name for group in source.vertex_groups]
    groups = {}
    for vertex, origin in enumerate(sources):
        strongest = sorted(source.data.vertices[origin].groups, key=lambda g: -g.weight)[:most]
        strongest = [g for g in strongest if g.weight > 0.005]
        total = sum(g.weight for g in strongest)
        for each in strongest:
            bone = names[each.group]
            if bone not in groups:
                groups[bone] = low.vertex_groups.new(name=bone)
            groups[bone].add([vertex], each.weight / total, "REPLACE")


def hand_over(thing, taker, givers, share):
    """Move part of some bones' weight to another bone. share is one number per vertex."""
    share = np.broadcast_to(share, len(thing.data.vertices))
    target = thing.vertex_groups.get(taker) or thing.vertex_groups.new(name=taker)
    giving = {thing.vertex_groups[name].index for name in givers if name in thing.vertex_groups}
    for vertex in np.flatnonzero(share > 0.001).tolist():
        moved = 0.0
        for index, weight in [(g.group, g.weight) for g in thing.data.vertices[vertex].groups if g.group in giving]:
            part = weight * float(share[vertex])
            thing.vertex_groups[index].add([vertex], weight - part, "REPLACE")
            moved += part
        if moved:
            target.add([vertex], moved, "ADD")


def crisp_edges(thing, degrees):
    """Smooth shading that still breaks at hems and folded edges."""
    select_only(thing)
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(degrees))


def fewer(source, name, triangles):
    """Collapse edges. Only for rigid parts that never bend, such as a boot or cap."""
    low = source.copy()
    low.data = source.data.copy()
    low.name = low.data.name = name
    bpy.context.scene.collection.objects.link(low)
    low.modifiers.clear()
    low.data.calc_loop_triangles()
    modifier = low.modifiers.new("Fewer", "DECIMATE")
    modifier.ratio = triangles / len(low.data.loop_triangles)
    apply_modifier(low, modifier)
    low.data.validate()                     # a thin piece can fold flat and leave the same face twice
    return low


# --- making surfaces -------------------------------------------------------------
def make_mesh(name, points, faces, tag=True):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(p) for p in points], [], faces)
    mesh.update()
    thing = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(thing)
    shade_smooth(thing)
    if tag:
        remember(thing)
    return thing


def shade_smooth(thing):
    thing.data.polygons.foreach_set("use_smooth", [True] * len(thing.data.polygons))


def grid_faces(rows, columns, closed):
    faces = []
    for row in range(rows - 1):
        for column in range(columns if closed else columns - 1):
            after = (column + 1) % columns
            faces.append((row * columns + column, row * columns + after,
                          (row + 1) * columns + after, (row + 1) * columns + column))
    return faces


def sheet(name, grid, thickness=0.0, closed=False):
    """Cloth-like surface from a (rows, columns, 3) array, thickened both ways."""
    rows, columns, _ = grid.shape
    thing = make_mesh(name, grid.reshape(-1, 3), grid_faces(rows, columns, closed))
    if thickness:
        solid = thing.modifiers.new("Thickness", "SOLIDIFY")
        solid.thickness, solid.offset = thickness, 0
        apply_modifier(thing, solid)
        remember(thing, (rows, columns, closed, 2))
    return thing


def ring(center, across, along, half_width, half_depth, sides, power=2.0):
    """Superellipse loop; power above 2 is boxier."""
    turn = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    c, s = np.cos(turn), np.sin(turn)
    c, s = np.sign(c) * abs(c) ** (2 / power), np.sign(s) * abs(s) ** (2 / power)
    return (np.asarray(center) + np.outer(c * half_width, across) + np.outer(s * half_depth, along))


def loft(name, rings):
    """Closed solid through a list of equal-length loops."""
    count = len(rings[0])
    points = np.concatenate(rings)
    faces = grid_faces(len(rings), count, True)
    faces += [tuple(range(count))[::-1], tuple(range(len(points) - count, len(points)))]
    thing = make_mesh(name, points, faces)
    fix_normals(thing)
    remember(thing, (len(rings), count, True, 1))
    return thing


def path_directions(path):
    """Unit direction at each point; a point with none borrows its neighbour's."""
    tangents = np.gradient(path, axis=0)
    lengths = np.linalg.norm(tangents, axis=1)
    moving = np.flatnonzero(lengths > 1e-9)
    if len(moving) == 0:
        raise ValueError("The path never goes anywhere")
    borrowed = np.maximum.accumulate(np.where(lengths > 1e-9, np.arange(len(path)), moving[0]))
    return tangents[borrowed] / lengths[borrowed][:, None]


def carried_sideways(tangents):
    """A sideways direction for each tangent, carried along the path so it never
    lines up with the tangent and the rings do not twist."""
    helper = (1.0, 0, 0) if abs(tangents[0][0]) < 0.8 else (0, 0, 1.0)
    before = Vector(tangents[0])
    across = before.cross(Vector(helper)).normalized()
    sideways = []
    for tangent in map(Vector, tangents):
        across = before.rotation_difference(tangent) @ across
        across = (across - tangent * across.dot(tangent)).normalized()
        sideways.append(np.array(across))
        before = tangent
    return sideways


def tube(name, path, radii, sides=8):
    """Round strand along a path, for tufts, laces and bars."""
    path = np.asarray(path, dtype=float)
    radii = np.broadcast_to(np.asarray(radii, dtype=float), len(path))
    tangents = path_directions(path)
    rings = [ring(point, across, np.cross(tangent, across), radius, radius, sides)
             for point, tangent, across, radius in zip(path, tangents, carried_sideways(tangents), radii)]
    return loft(name, rings)


def curve_through(path, samples):
    """Catmull-Rom curve through the given points."""
    path = np.asarray(path, dtype=float)
    padded = np.vstack([2 * path[0] - path[1], path, 2 * path[-1] - path[-2]])
    result = []
    for position in np.linspace(0, len(path) - 1, samples):
        index = min(int(position), len(path) - 2)
        t = position - index
        a, b, c, d = padded[index:index + 4]
        result.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2
                             + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(result)


# --- mesh housekeeping -------------------------------------------------------------
def select_only(thing):
    bpy.ops.object.select_all(action="DESELECT")
    thing.select_set(True)
    bpy.context.view_layer.objects.active = thing


def apply_modifier(thing, modifier):
    """Make one modifier permanent. The rest stay live: applying an Armature would
    bake whatever pose the rig happens to be in."""
    select_only(thing)
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def subdivide(thing, levels):
    """Catmull-Clark. The first vertices of the result are the old vertices in order,
    which is what lets the game mesh be read back out of the finished sculpt."""
    coarse = len(thing.data.vertices)
    modifier = thing.modifiers.new("Levels", "SUBSURF")
    modifier.levels = modifier.render_levels = levels
    apply_modifier(thing, modifier)
    place = read_tag(thing, "place")
    place[coarse:] = 0
    write_tag(thing, "place", place)
    shade_smooth(thing)


def fuse(name, parts, voxel, passes=2):
    """Join overlapping masses into one skin, like pressing lumps of clay together."""
    bpy.ops.object.select_all(action="DESELECT")
    for part in parts:
        part.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    if len(parts) > 1:
        bpy.ops.object.join()
    thing = bpy.context.view_layer.objects.active
    thing.name = thing.data.name = name
    modifier = thing.modifiers.new("Fuse", "REMESH")
    modifier.mode, modifier.voxel_size = "VOXEL", voxel
    apply_modifier(thing, modifier)
    write_points(thing, relax(thing, read_points(thing), passes))
    shade_smooth(thing)
    return thing


def join(name, parts):
    bpy.ops.object.select_all(action="DESELECT")
    for part in parts:
        part.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    thing = bpy.context.view_layer.objects.active
    thing.name = thing.data.name = name
    return thing


def fix_normals(thing):
    mesh = bmesh.new()
    mesh.from_mesh(thing.data)
    bmesh.ops.recalc_face_normals(mesh, faces=mesh.faces)
    mesh.to_mesh(thing.data)
    mesh.free()


def weld_to_quads(thing):
    """Undo a game export: join split vertices and pair triangles back into quads."""
    mesh = bmesh.new()
    mesh.from_mesh(thing.data)
    bmesh.ops.remove_doubles(mesh, verts=mesh.verts, dist=1e-5)
    bmesh.ops.join_triangles(mesh, faces=mesh.faces, angle_face_threshold=3.14,
                             angle_shape_threshold=3.14)
    for edge in mesh.edges:
        edge.smooth = True
    mesh.to_mesh(thing.data)
    mesh.free()
    if thing.data.has_custom_normals:
        select_only(thing)
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    shade_smooth(thing)


def copy_part(source, name, keep_face, cuts=()):
    """New object from part of a mesh. cuts are (point, normal) planes; the side the
    normal points to is removed, leaving a clean hem."""
    thing = source.copy()
    thing.data = source.data.copy()
    thing.name = thing.data.name = name
    bpy.context.scene.collection.objects.link(thing)
    mesh = bmesh.new()
    mesh.from_mesh(thing.data)
    unwanted = [f for f in mesh.faces if not keep_face(f.calc_center_median())]
    bmesh.ops.delete(mesh, geom=unwanted, context="FACES")
    for point, normal in cuts:
        bmesh.ops.bisect_plane(mesh, geom=mesh.verts[:] + mesh.edges[:] + mesh.faces[:],
                               dist=1e-4, plane_co=point, plane_no=normal, clear_outer=True)
    mesh.to_mesh(thing.data)
    mesh.free()
    remember(thing)
    return thing


def group_weight(thing, prefixes):
    """Summed weight per vertex of every bone whose name starts with a prefix."""
    wanted = {g.index for g in thing.vertex_groups if g.name.startswith(tuple(prefixes))}
    return np.array([sum(g.weight for g in v.groups if g.group in wanted)
                     for v in thing.data.vertices])


def surface_tree(things):
    points, faces = [], []
    for thing in things:
        start = len(points)
        points += [thing.matrix_world @ v.co for v in thing.data.vertices]
        faces += [[start + i for i in p.vertices] for p in thing.data.polygons]
    return BVHTree.FromPolygons(points, faces)


def lay_on(tree, path, lift):
    """Drop a path onto a surface and return the points and their outward normals."""
    laid, outward = [], []
    for point in path:
        spot, normal, _, _ = tree.find_nearest(Vector(point))
        laid.append(np.array(spot + normal * lift))
        outward.append(np.array(normal))
    return np.array(laid), np.array(outward)


def ribbon(name, path, normals, width, thickness, columns=5):
    """Flat strap along a path, facing the given normals."""
    tangents = np.gradient(np.asarray(path), axis=0)
    across = np.cross(tangents, normals)
    across /= np.linalg.norm(across, axis=1)[:, None]
    offsets = np.linspace(-0.5, 0.5, columns) * width
    grid = np.asarray(path)[:, None, :] + across[:, None, :] * offsets[None, :, None]
    return sheet(name, grid, thickness)


# --- skin and paint ------------------------------------------------------------------
def bind(thing, armature):
    """Skin to the armature without moving the mesh, wherever either of them stands."""
    bpy.context.view_layer.update()
    place = thing.matrix_world.copy()
    for modifier in [m for m in thing.modifiers if m.type == "ARMATURE"]:
        thing.modifiers.remove(modifier)
    modifier = thing.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    thing.parent = armature
    thing.matrix_world = place


def bind_rigid(thing, armature, bone):
    thing.vertex_groups.clear()
    thing.vertex_groups.new(name=bone).add(range(len(thing.data.vertices)), 1.0, "REPLACE")
    bind(thing, armature)


def bind_like(thing, source, armature):
    """Copy weights from the nearest surface of an already weighted mesh."""
    thing.vertex_groups.clear()
    for group in source.vertex_groups:
        thing.vertex_groups.new(name=group.name)
    transfer = thing.modifiers.new("Weights", "DATA_TRANSFER")
    transfer.object = source
    transfer.use_vert_data = True
    transfer.data_types_verts = {"VGROUP_WEIGHTS"}
    transfer.vert_mapping = "POLYINTERP_NEAREST"
    apply_modifier(thing, transfer)
    bind(thing, armature)


def paint(thing, colors):
    """Store one linear RGB colour per vertex; the material reads it as 'Paint'."""
    layer = thing.data.color_attributes.get("Paint") or \
        thing.data.color_attributes.new("Paint", "FLOAT_COLOR", "POINT")
    rgba = np.ones((len(thing.data.vertices), 4))
    rgba[:, :3] = colors
    layer.data.foreach_set("color", rgba.ravel())


def material(name, color=None, roughness=0.8, metallic=0.0):
    """Plain colour, or the vertex paint when no colour is given."""
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    shader = made.node_tree.nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    if color is None:
        attribute = made.node_tree.nodes.new("ShaderNodeVertexColor")
        attribute.layer_name = "Paint"
        made.node_tree.links.new(attribute.outputs["Color"], shader.inputs["Base Color"])
    else:
        shader.inputs["Base Color"].default_value = (*color, 1)
    return made


def dress(thing, made):
    thing.data.materials.clear()
    thing.data.materials.append(made)
