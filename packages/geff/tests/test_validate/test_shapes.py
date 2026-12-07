from typing import ClassVar

import numpy as np
import pytest

from geff.validate.shapes import (
    validate_ellipsoid,
    validate_mesh,
    validate_polygon,
    validate_sphere,
)
from geff_spec import Axis

AXES_2D: list[Axis] = [Axis(name="x", type="space"), Axis(name="y", type="space")]
AXES_3D: list[Axis] = [
    Axis(name="x", type="space"),
    Axis(name="y", type="space"),
    Axis(name="z", type="space"),
]


def _object_array(items: list[np.ndarray]) -> np.ndarray:
    """Build a 1D object array of per-node arrays, even when the per-node shapes coincide.

    `np.array(items, dtype=object)` only produces a ragged container when numpy can't
    broadcast `items` into a single dense array; when every item happens to share the same
    shape, it silently stacks them into a dense `object`-dtype array instead.
    """
    arr = np.empty(len(items), dtype=object)
    for i, item in enumerate(items):
        arr[i] = item
    return arr


class Test_validate_ellipsoid:
    axes_2d: ClassVar[list[Axis]] = AXES_2D
    axes_3d: ClassVar[list[Axis]] = AXES_3D

    def test_axes(self):
        arr = np.ones((10, 2, 2))
        # Must provided axes
        with pytest.raises(
            ValueError, match="Must define space axes in order to have ellipsoid data"
        ):
            validate_ellipsoid(arr, None)

        # Axes must be spatial
        axes = [Axis(name="t", type="time"), Axis(name="c", type="channel")]
        with pytest.raises(
            ValueError, match="Must define space axes in order to have ellipsoid data"
        ):
            validate_ellipsoid(arr, axes)

    def test_square_matrix(self):
        arr = np.ones((10, 2, 5))
        with pytest.raises(
            ValueError, match="Spatial dimensions of covariance matrix must be equal"
        ):
            validate_ellipsoid(arr, self.axes_2d)

    def test_ndim(self):
        # A single (d, d) matrix has ndim 2, not 3, and must be rejected.
        arr = np.eye(2)
        with pytest.raises(
            ValueError, match=r"Ellipsoid covariance matrix must have .* dimensions"
        ):
            validate_ellipsoid(arr, self.axes_3d)

    def test_matrix_size_must_match_spatial_dim(self):
        # A 2D graph carrying 3x3 matrices must be rejected now that the
        # matrix size is checked against the spatial dim.
        arr = np.tile(np.diag([1.0, 2.0, 3.0]), (10, 1, 1))  # shape (10, 3, 3)
        with pytest.raises(ValueError, match="must equal the spatial dim"):
            validate_ellipsoid(arr, self.axes_2d)

    def test_symmetric(self):
        arr = np.ones((10, 2, 2))
        arr[:, 0, 1] = 0
        with pytest.raises(ValueError, match="Ellipsoid covariance matrices must be symmetric"):
            validate_ellipsoid(arr, self.axes_2d)

    def test_pos_def(self):
        arr = np.ones((10, 2, 2))
        with pytest.raises(
            ValueError, match="Ellipsoid covariance matrices must be positive-definite"
        ):
            validate_ellipsoid(arr, self.axes_2d)

    def test_missing_rows_are_excluded(self):
        # A non positive-definite matrix at a missing index must not raise.
        arr = np.tile(np.eye(2), (3, 1, 1))
        arr[1] = np.ones((2, 2))  # not positive-definite, but flagged missing
        missing = np.array([False, True, False])
        validate_ellipsoid(arr, self.axes_2d, missing)

        # Sanity check: without the missing mask, the bad row is caught.
        with pytest.raises(
            ValueError, match="Ellipsoid covariance matrices must be positive-definite"
        ):
            validate_ellipsoid(arr, self.axes_2d)

    def test_3d_data(self):
        arr = np.tile(np.diag([1.0, 2.0, 3.0]), (10, 1, 1))  # shape (10, 3, 3)
        validate_ellipsoid(arr, self.axes_3d)


class Test_validate_sphere:
    def test_not_1d(self):
        with pytest.raises(ValueError, match="Sphere radius values must be 1D"):
            validate_sphere(np.ones((2, 2, 2)))

    def test_negative_radius(self):
        with pytest.raises(ValueError, match=r"Sphere radius values must be non-negative."):
            validate_sphere(np.full((2), fill_value=-1))

    def test_missing_rows_are_excluded(self):
        radius = np.array([1.0, -5.0, 2.0])
        missing = np.array([False, True, False])
        validate_sphere(radius, missing)

        with pytest.raises(ValueError, match=r"Sphere radius values must be non-negative."):
            validate_sphere(radius)


class Test_validate_polygon:
    def _polygon(self, *point_counts: int, ndim: int = 2) -> np.ndarray:
        return _object_array([np.ones((n, ndim), dtype="float64") for n in point_counts])

    def test_no_space_axes(self):
        polygon = self._polygon(3)
        with pytest.raises(
            ValueError, match="Must define space axes in order to have polygon data"
        ):
            validate_polygon(polygon, None)

    def test_wrong_ndim(self):
        polygon = _object_array([np.ones(3)])
        with pytest.raises(ValueError, match="Polygon points must be a 2D array"):
            validate_polygon(polygon, AXES_2D)

    def test_wrong_spatial_dims(self):
        polygon = self._polygon(3, ndim=3)
        with pytest.raises(ValueError, match="Polygon points must have 2 spatial dimensions"):
            validate_polygon(polygon, AXES_2D)

    def test_too_few_points(self):
        polygon = self._polygon(2)
        with pytest.raises(ValueError, match="Polygon must have at least 3 points"):
            validate_polygon(polygon, AXES_2D)

    def test_non_finite(self):
        polygon = self._polygon(3)
        polygon[0][0, 0] = np.nan
        with pytest.raises(ValueError, match="Polygon points must be finite"):
            validate_polygon(polygon, AXES_2D)

    def test_valid_polygon(self):
        polygon = self._polygon(3, 4, 5)
        validate_polygon(polygon, AXES_2D)

    def test_missing_rows_are_skipped(self):
        polygon = self._polygon(3, 2)
        missing = np.array([False, True])
        validate_polygon(polygon, AXES_2D, missing)

        with pytest.raises(ValueError, match="Polygon must have at least 3 points"):
            validate_polygon(polygon, AXES_2D)


class Test_validate_mesh:
    def _mesh_node(
        self, n_vertices: int, triangles: list[list[int]]
    ) -> tuple[np.ndarray, np.ndarray]:
        verts = np.ones((n_vertices, 3), dtype="float64")
        tris = np.array(triangles, dtype="int64")
        return verts, tris

    def _mesh(self, *nodes: tuple[int, list[list[int]]]) -> tuple[np.ndarray, np.ndarray]:
        verts_list = []
        tris_list = []
        for n_vertices, triangles in nodes:
            v, t = self._mesh_node(n_vertices, triangles)
            verts_list.append(v)
            tris_list.append(t)
        return _object_array(verts_list), _object_array(tris_list)

    def test_not_3_space_axes(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]))
        with pytest.raises(
            ValueError, match="Must define exactly 3 space axes in order to have mesh data"
        ):
            validate_mesh(vertices, triangles, AXES_2D)

    def test_mismatched_missing_masks(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]), (3, [[0, 1, 2]]))
        with pytest.raises(ValueError, match="Missing mask for mesh 'triangles' must match"):
            validate_mesh(
                vertices,
                triangles,
                AXES_3D,
                vertices_missing=np.array([False, True]),
                triangles_missing=np.array([False, False]),
            )

    def test_too_few_vertices(self):
        vertices, triangles = self._mesh((2, [[0, 1, 0]]))
        with pytest.raises(ValueError, match="Mesh must have at least 3 vertices"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_too_few_triangles(self):
        vertices = _object_array([np.ones((3, 3))])
        triangles = _object_array([np.empty((0, 3), dtype="int64")])
        with pytest.raises(ValueError, match="Mesh must have at least 1 triangle"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_non_integer_triangle_dtype(self):
        vertices = _object_array([np.ones((3, 3))])
        triangles = _object_array([np.zeros((1, 3), dtype="float64")])
        with pytest.raises(ValueError, match="Mesh triangle indices must be integers"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_triangle_index_out_of_bounds(self):
        vertices, triangles = self._mesh((3, [[0, 1, 3]]))
        with pytest.raises(ValueError, match="Mesh triangle indices must be in the range"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_degenerate_triangle(self):
        vertices, triangles = self._mesh((3, [[0, 1, 1]]))
        with pytest.raises(ValueError, match="Mesh triangles must reference 3 distinct vertices"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_vertex_normals_shape_mismatch(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]))
        vertex_normals = _object_array([np.ones((2, 3))])
        with pytest.raises(
            ValueError, match="Mesh vertex normals must have the same shape as vertices"
        ):
            validate_mesh(vertices, triangles, AXES_3D, vertex_normals=vertex_normals)

    def test_triangle_normals_shape_mismatch(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]))
        triangle_normals = _object_array([np.ones((2, 3))])
        with pytest.raises(ValueError, match=r"Mesh triangle normals must have shape \(1, 3\)"):
            validate_mesh(vertices, triangles, AXES_3D, triangle_normals=triangle_normals)

    def test_non_finite_vertices(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]))
        vertices[0][0, 0] = np.nan
        with pytest.raises(ValueError, match="Mesh vertices must be finite"):
            validate_mesh(vertices, triangles, AXES_3D)

    def test_valid_mesh(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]), (4, [[0, 1, 2], [1, 2, 3]]))
        vertex_normals = _object_array([np.ones((3, 3)), np.ones((4, 3))])
        triangle_normals = _object_array([np.ones((1, 3)), np.ones((2, 3))])
        validate_mesh(
            vertices,
            triangles,
            AXES_3D,
            vertex_normals=vertex_normals,
            triangle_normals=triangle_normals,
        )

    def test_missing_rows_are_skipped(self):
        vertices, triangles = self._mesh((3, [[0, 1, 2]]), (2, [[0, 1, 0]]))
        missing = np.array([False, True])
        validate_mesh(
            vertices, triangles, AXES_3D, vertices_missing=missing, triangles_missing=missing
        )

        with pytest.raises(ValueError, match="Mesh must have at least 3 vertices"):
            validate_mesh(vertices, triangles, AXES_3D)
