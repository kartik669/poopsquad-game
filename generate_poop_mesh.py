"""Script to generate a 3D Poop mesh (OBJ) and compile it to Ballistica .bob format."""

import sys
import math
from pathlib import Path

# Add ballistica/tools to path to import native compiler
tools_dir = Path(r"c:\Users\karti\OneDrive\Desktop\game realtime\ballistica\tools")
if str(tools_dir) not in sys.path:
    sys.path.insert(0, str(tools_dir))

from bacommontools.meshcompile import compile_mesh, read_mesh


def generate_poop_obj(obj_path: Path):
    """
    Generates a 3D spiral poop mesh in Wavefront OBJ format.
    
    Dimensions:
    - Base centered around Y = -0.32, radius ~ 0.32.
    - Top tip ends at (0, 0.35, 0), exactly matching kFuseOffset = 0.35f in bomb_node.cc!
    - Bounding sphere radius ~ 0.35, perfectly fitting Ballistica's ODE collision sphere.
    """
    num_curve_steps = 72    # steps along the spiral spine
    num_cross_steps = 16    # points around each cross section
    revolutions = 2.75      # number of full spiral loops

    # Curve spine points and radii
    curve_points = []
    tangents = []
    tube_radii = []

    for i in range(num_curve_steps + 1):
        t = i / num_curve_steps  # 0.0 to 1.0

        # Height goes from -0.30 at base up to +0.35 at tip
        y = -0.30 + 0.65 * (t ** 0.85)

        # Main spiral radius (distance from central Y axis)
        # Starts wide at bottom (~0.18), tapers to 0 at top
        r_spiral = 0.17 * (1.0 - (t ** 1.1)) * (1.0 - 0.15 * math.sin(t * math.pi))

        # Spiral angle
        theta = t * revolutions * 2.0 * math.pi

        x = r_spiral * math.cos(theta)
        z = r_spiral * math.sin(theta)

        # Cross section tube radius (thickness of the coil)
        # Base layer is thicker, upper layers taper down
        r_tube = (0.13 * (1.0 - 0.82 * t)) * (1.0 + 0.12 * math.cos(theta * 0.5))

        curve_points.append((x, y, z))
        tube_radii.append(max(0.012, r_tube))

    # Calculate tangents along the curve
    for i in range(len(curve_points)):
        if i == 0:
            dx = curve_points[1][0] - curve_points[0][0]
            dy = curve_points[1][1] - curve_points[0][1]
            dz = curve_points[1][2] - curve_points[0][2]
        elif i == len(curve_points) - 1:
            dx = curve_points[-1][0] - curve_points[-2][0]
            dy = curve_points[-1][1] - curve_points[-2][1]
            dz = curve_points[-1][2] - curve_points[-2][2]
        else:
            dx = curve_points[i + 1][0] - curve_points[i - 1][0]
            dy = curve_points[i + 1][1] - curve_points[i - 1][1]
            dz = curve_points[i + 1][2] - curve_points[i - 1][2]

        mag = math.sqrt(dx * dx + dy * dy + dz * dz)
        if mag > 1e-6:
            tangents.append((dx / mag, dy / mag, dz / mag))
        else:
            tangents.append((0.0, 1.0, 0.0))

    # Construct coordinate frames (normal and binormal) for each ring
    frames = []
    # Arbitrary initial normal
    init_tangent = tangents[0]
    up = (0.0, 1.0, 0.0) if abs(init_tangent[1]) < 0.9 else (1.0, 0.0, 0.0)
    # Cross product: binormal = tangent x up
    bx = init_tangent[1] * up[2] - init_tangent[2] * up[1]
    by = init_tangent[2] * up[0] - init_tangent[0] * up[2]
    bz = init_tangent[0] * up[1] - init_tangent[1] * up[0]
    bmag = math.sqrt(bx * bx + by * by + bz * bz)
    binormal = (bx / bmag, by / bmag, bz / bmag)
    # normal = binormal x tangent
    nx = binormal[1] * init_tangent[2] - binormal[2] * init_tangent[1]
    ny = binormal[2] * init_tangent[0] - binormal[0] * init_tangent[2]
    nz = binormal[0] * init_tangent[1] - binormal[1] * init_tangent[0]
    normal = (nx, ny, nz)
    frames.append((normal, binormal))

    # Parallel transport along the curve to prevent twisting
    for i in range(1, len(tangents)):
        t_prev = tangents[i - 1]
        t_curr = tangents[i]
        # Axis of rotation between tangents
        ax = t_prev[1] * t_curr[2] - t_prev[2] * t_curr[1]
        ay = t_prev[2] * t_curr[0] - t_prev[0] * t_curr[2]
        az = t_prev[0] * t_curr[1] - t_prev[1] * t_curr[0]
        angle = math.acos(max(-1.0, min(1.0, t_prev[0] * t_curr[0] + t_prev[1] * t_curr[1] + t_prev[2] * t_curr[2])))

        norm_prev, binorm_prev = frames[-1]
        if angle > 1e-4:
            amag = math.sqrt(ax * ax + ay * ay + az * az)
            if amag > 1e-6:
                ux, uy, uz = ax / amag, ay / amag, az / amag
                
                # Rodrigues rotation formula
                def rotate_vec(v, axis, th):
                    cos_th = math.cos(th)
                    sin_th = math.sin(th)
                    dot = v[0] * axis[0] + v[1] * axis[1] + v[2] * axis[2]
                    cross_x = axis[1] * v[2] - axis[2] * v[1]
                    cross_y = axis[2] * v[0] - axis[0] * v[2]
                    cross_z = axis[0] * v[1] - axis[1] * v[0]
                    return (
                        v[0] * cos_th + cross_x * sin_th + axis[0] * dot * (1.0 - cos_th),
                        v[1] * cos_th + cross_y * sin_th + axis[1] * dot * (1.0 - cos_th),
                        v[2] * cos_th + cross_z * sin_th + axis[2] * dot * (1.0 - cos_th),
                    )

                norm_curr = rotate_vec(norm_prev, (ux, uy, uz), angle)
                binorm_curr = rotate_vec(binorm_prev, (ux, uy, uz), angle)
            else:
                norm_curr, binorm_curr = norm_prev, binorm_prev
        else:
            norm_curr, binorm_curr = norm_prev, binorm_prev

        frames.append((norm_curr, binorm_curr))

    # Generate vertices, UVs, and normals
    # We will produce grid vertices of shape (num_curve_steps + 1) x (num_cross_steps + 1)
    vertices = []
    uvs = []
    normals = []

    for i in range(num_curve_steps + 1):
        cx, cy, cz = curve_points[i]
        norm, binorm = frames[i]
        r = tube_radii[i]
        v_coord = i / num_curve_steps

        for j in range(num_cross_steps + 1):
            u_coord = j / num_cross_steps
            phi = u_coord * 2.0 * math.pi

            # Add subtle rounded ridges along cross section (lobes for organic soft poop look)
            flute = 1.0 + 0.08 * math.cos(3.0 * phi)
            eff_r = r * flute

            # Direction in cross section
            cos_phi = math.cos(phi)
            sin_phi = math.sin(phi)

            dir_x = norm[0] * cos_phi + binorm[0] * sin_phi
            dir_y = norm[1] * cos_phi + binorm[1] * sin_phi
            dir_z = norm[2] * cos_phi + binorm[2] * sin_phi

            vx = cx + eff_r * dir_x
            vy = cy + eff_r * dir_y
            vz = cz + eff_r * dir_z

            # Normal pointing outwards
            n_mag = math.sqrt(dir_x * dir_x + dir_y * dir_y + dir_z * dir_z)
            nx = dir_x / n_mag
            ny = dir_y / n_mag
            nz = dir_z / n_mag

            vertices.append((vx, vy, vz))
            uvs.append((u_coord, v_coord))
            normals.append((nx, ny, nz))

    # Bottom cap
    bottom_center_idx = len(vertices) + 1
    bc = curve_points[0]
    vertices.append((bc[0], bc[1] - tube_radii[0] * 0.5, bc[2]))
    uvs.append((0.5, 0.0))
    normals.append((0.0, -1.0, 0.0))

    # Top tip vertex
    top_tip_idx = len(vertices) + 1
    # Apex tip at (0, 0.35, 0)
    vertices.append((0.0, 0.35, 0.0))
    uvs.append((0.5, 1.0))
    normals.append((0.0, 1.0, 0.0))

    # Generate faces
    faces = []
    verts_per_ring = num_cross_steps + 1

    for i in range(num_curve_steps):
        ring_start = i * verts_per_ring
        next_ring_start = (i + 1) * verts_per_ring

        for j in range(num_cross_steps):
            v1 = ring_start + j + 1
            v2 = ring_start + j + 2
            v3 = next_ring_start + j + 2
            v4 = next_ring_start + j + 1

            # Two triangles for quad
            faces.append((v1, v2, v3))
            faces.append((v1, v3, v4))

    # Bottom cap fan
    for j in range(num_cross_steps):
        v1 = bottom_center_idx
        v2 = j + 2
        v3 = j + 1
        faces.append((v1, v2, v3))

    # Top cap fan to pointed tip
    last_ring_start = num_curve_steps * verts_per_ring
    for j in range(num_cross_steps):
        v1 = last_ring_start + j + 1
        v2 = last_ring_start + j + 2
        v3 = top_tip_idx
        faces.append((v1, v2, v3))

    # Write out OBJ file
    with open(obj_path, "w", encoding="utf-8") as f:
        f.write("# Ballistica 3D Poop Mesh\n")
        f.write(f"# Vertices: {len(vertices)}, Faces: {len(faces)}\n")
        for v in vertices:
            f.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
        for uv in uvs:
            f.write(f"vt {uv[0]:.6f} {uv[1]:.6f}\n")
        for n in normals:
            f.write(f"vn {n[0]:.6f} {n[1]:.6f} {n[2]:.6f}\n")
        for tri in faces:
            f.write(f"f {tri[0]}/{tri[0]}/{tri[0]} {tri[1]}/{tri[1]}/{tri[1]} {tri[2]}/{tri[2]}/{tri[2]}\n")

    print(f"Successfully generated OBJ: {obj_path} with {len(vertices)} vertices and {len(faces)} faces.")


if __name__ == "__main__":
    out_obj = Path(r"c:\Users\karti\OneDrive\Desktop\game realtime\ballistica\src\assets\ba_data\meshes\poop.obj")
    out_bob = Path(r"c:\Users\karti\OneDrive\Desktop\game realtime\ballistica\src\assets\ba_data\meshes\poop.bob")

    generate_poop_obj(out_obj)
    print("Compiling OBJ to BOB...")
    res = compile_mesh(out_obj, out_bob)
    print(f"Compilation finished! Stats: {res}")

    # Verify output with read_mesh
    parsed = read_mesh(out_bob)
    print(f"Verified BOB file: {len(parsed.vertices)} vertices, {len(parsed.indices)//3} triangles.")
