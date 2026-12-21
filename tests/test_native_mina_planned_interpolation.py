import unittest
from scripts.native_mina_desktop_gain import grid_at
from scripts.native_mina_matrix import GRID,SKILLS

class PlannedInterpolationTests(unittest.TestCase):
    def test_identical_every_centirate_and_reference(self):
        grid=[{k:(i+1)*.123456789+(j+1)*.29876543 for j,k in enumerate(SKILLS)} for i in range(len(GRID))]
        ref=[{k:v+.75 for k,v in row.items()} for row in grid]
        for record in ({"grid":grid},{"grid":grid,"reference_grid":ref}):
            for r in range(70,201):
                self.assertEqual(grid_at(record,r/100),grid_at(record,r/100,legacy=True))
