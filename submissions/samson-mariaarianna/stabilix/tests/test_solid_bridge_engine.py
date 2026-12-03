"""Geometric and interchange checks for the procedural solid engine."""
from collections import Counter
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from core.structural_model import StructuralModel
from rendering.bridge_model_export import export_bridge
from rendering.bridge_presentation import deck_details, pylon_envelopes
from rendering.solid_bridge_geometry import catalog, generate_steel_member, section_rectangles, solver_axes


class SolidBridgeEngineTests(unittest.TestCase):
    def shell(self, faces):
        edges = Counter((a,b) for face in faces for a,b in zip(face, np.roll(face,-1)))
        self.assertTrue(edges)
        self.assertTrue(all(count == 1 and edges[b,a] == 1 for (a,b),count in edges.items()))

    def test_catalog_sections_are_closed_at_model_endpoints(self):
        for label in ("W36X925", "HSS34X10X1", "HSS4X4X1/4", "PIPE12STD",
                      "C15X50", "L12X12X1", "WT22X204"):
            section = type("Section", (), {"name": label})()
            with self.subTest(section=label):
                profile, description = section_rectangles(section)
                self.assertTrue(description.startswith("AISC"))
                for end in ((4.,5.,6.), (0.,0.,6.), (5.,0.,0.)):
                    vertices, faces = generate_steel_member((0.,0.,0.), end, profile, 27.)
                    length, axes = solver_axes()((0,0,0), end, 27)
                    local = vertices @ axes.T
                    np.testing.assert_allclose(local[:,0].min(), 0, atol=1e-10)
                    np.testing.assert_allclose(local[:,0].max(), length, atol=1e-10)
                    self.shell(faces)
                    tri = local[faces]
                    volume = np.einsum("ij,ij->i", tri[:,0], np.cross(tri[:,1],tri[:,2])).sum()/6
                    self.assertGreater(volume, 0)
                    if label.startswith("W36"):
                        shape = catalog()[label]
                        np.testing.assert_allclose(np.ptp(local,axis=0), (length,shape["d"]*.0254,shape["bf"]*.0254))
                    if label.startswith(("HSS", "PIPE")):
                        end_triangles = tri[np.isclose(tri[:,:,0],0,atol=1e-10).all(axis=1)]
                        yz = end_triangles[:,:,1:]
                        a,b,c = yz.transpose(1,0,2)
                        cross = lambda u,v: u[:,0]*v[:,1]-u[:,1]*v[:,0]
                        signs = np.column_stack((cross(b-a,-a),cross(c-b,-b),cross(a-c,-c)))
                        self.assertFalse(np.any(np.all(signs>=-1e-12,axis=1) | np.all(signs<=1e-12,axis=1)))

    def test_deck_details_stay_within_modeled_bay_edges(self):
        a,b = (4.,-3.,3.,12.), (12.,-4.,4.,14.)
        rails,paint,walk = deck_details([(a,b,.2)])
        for points in (rails,paint[0],walk[0]):
            fraction = (points[:,0]-a[0])/(b[0]-a[0])
            self.assertTrue(np.all((0 <= fraction) & (fraction <= 1)))
            self.assertTrue(np.all(-(3+fraction) <= points[:,1]))
            self.assertTrue(np.all(points[:,1] <= 3+fraction))
        for points,triangles in (paint,walk):
            self.assertTrue(np.all(triangles < len(points)))
        np.testing.assert_allclose(rails[:2,2],[12.78,14.78])

    def test_pylon_envelopes_require_closed_source_edges(self):
        nodes = [(x,y,z) for z in (0.,3.) for x,y in ((0.,0.),(4.,0.),(4.,1.),(0.,1.))]
        edges = [(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)]
        points = np.asarray([nodes[i] for edge in edges for i in edge])
        vertices,faces = pylon_envelopes(points)
        np.testing.assert_allclose(vertices,nodes)
        self.assertEqual(faces.shape,(12,3))
        self.assertEqual(len(pylon_envelopes(points[:-2])[0]),0)

    def test_export_preserves_member_identity_axes_and_visual_deck(self):
        model = StructuralModel()
        model.add_node(6,1,2,3)
        model.add_node(9,4,6,3)
        model.add_member(42,6,9,group="ARCH_CHORD")
        vertices, faces = generate_steel_member((1,2,3),(4,6,3),[(0,0,.2,.15)])
        with TemporaryDirectory() as directory:
            path = Path(directory)/"bridge.glb"
            export_bridge(path, model, {42:(vertices,faces)}, {}, (vertices,faces), {})
            data = path.read_bytes()
        self.assertEqual(struct.unpack_from("<4sII",data), (b"glTF",2,len(data)))
        size, tag = struct.unpack_from("<I4s",data,12)
        self.assertEqual(tag,b"JSON")
        doc = json.loads(data[20:20+size])
        self.assertEqual(doc["nodes"][0]["extras"]["member_id"],42)
        self.assertEqual(doc["nodes"][0]["extras"]["node_j"],9)
        self.assertTrue(doc["nodes"][1]["extras"]["visual_only"])
        length, binary = struct.unpack_from("<I4s",data,20+size)
        self.assertEqual((length,binary),(doc["buffers"][0]["byteLength"],b"BIN\0"))
        points = np.frombuffer(data, dtype="<f4", count=faces.size*3, offset=28+size).reshape(-1,3)
        np.testing.assert_allclose(points, vertices[faces].reshape(-1,3)[:,[0,2,1]]*(1,1,-1), atol=1e-6)
