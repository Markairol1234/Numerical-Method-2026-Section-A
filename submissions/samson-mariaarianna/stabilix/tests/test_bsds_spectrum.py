import unittest

from core.bsds_spectrum import level_one_spectrum, level_two_spectrum


class BSDSSpectrumTests(unittest.TestCase):
    def test_level_two_type_iii_interpolation_and_branches(self):
        spectrum = level_two_spectrum("III", .45, .90, .35)
        self.assertAlmostEqual(spectrum.fpga, .85)
        self.assertAlmostEqual(spectrum.fa, 1.02)
        self.assertAlmostEqual(spectrum.fv, 2.60)
        self.assertAlmostEqual(spectrum.acceleration(0.), .3825)
        self.assertAlmostEqual(spectrum.acceleration(spectrum.t_0 / 2), (.3825 + .918) / 2)
        self.assertAlmostEqual(spectrum.acceleration(spectrum.t_0), .918)
        self.assertAlmostEqual(spectrum.acceleration(spectrum.t_s), .918)
        self.assertAlmostEqual(spectrum.acceleration(2.), .455)

    def test_level_two_rejects_missing_hazard(self):
        with self.assertRaisesRegex(ValueError, "requires positive mapped"):
            level_two_spectrum("III", .45, .90, None)

    def test_level_one_zone_boundaries(self):
        for s1, zone in ((None, 1.), (.25, .70), (.35, .85), (.36, 1.)):
            with self.subTest(s1=s1):
                cz, cd, rows = level_one_spectrum("III", [.339, .34, 3.], s1)
                self.assertEqual((cz, cd), (zone, 1.))
                for (_, base, adjusted), expected in zip(rows, (.34, .306, .153)):
                    self.assertAlmostEqual(base, expected)
                    self.assertAlmostEqual(adjusted, zone * expected)
