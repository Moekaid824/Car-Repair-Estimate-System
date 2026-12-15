"""Regression tests for the expanded photo damage location selector."""
import unittest
from pathlib import Path
from reliability import PHOTO_LOCATIONS, photo_side_conflicts, description_side_conflicts


def analysis(line, cid='rear_lamps', status='visible damage'):
    return {'visible_damage':[line] if status=='visible damage' else [], 'description':'', 'components':[{'id':cid,'status':status,'evidence':line}]}


class PhotoLocationTests(unittest.TestCase):
    def test_new_corners_and_center_choices(self):
        for location,anchor in {'front_left':'left','front_center':'both','front_right':'right','rear_left':'left','rear_center':'both','rear_right':'right'}.items():
            self.assertEqual(PHOTO_LOCATIONS[location][0],anchor)

    def test_corners_preserve_vehicle_side(self):
        for location in ('left','front_left','rear_left'):
            self.assertFalse(photo_side_conflicts(analysis('Left taillight cracked'),location))
            self.assertTrue(photo_side_conflicts(analysis('Right tail light cracked'),location))
        for location in ('right','front_right','rear_right'):
            self.assertFalse(photo_side_conflicts(analysis('Right tail lamp cracked'),location))
            self.assertTrue(photo_side_conflicts(analysis('Driver-side quarter panel crushed'),location))

    def test_component_id_conflicts(self):
        self.assertTrue(photo_side_conflicts(analysis('Crushed panel','right_quarter'),'rear_left'))
        self.assertFalse(photo_side_conflicts(analysis('Crushed panel','left_quarter'),'rear_left'))
        self.assertFalse(photo_side_conflicts(analysis('Inspect right quarter','right_quarter','inspection required'),'rear_left'))

    def test_center_views_and_unknown(self):
        for location in ('front_center','rear_center','both'):
            self.assertFalse(photo_side_conflicts(analysis('Left and right rear lamps cracked'),location))
        self.assertTrue(photo_side_conflicts(analysis('Left rear quarter panel crushed'),'unknown'))
        self.assertFalse(photo_side_conflicts(analysis('Rear bumper detached'),'unknown'))

    def test_rewrite_preserves_rear_side(self):
        self.assertTrue(description_side_conflicts('Left taillight cracked','Right taillight cracked'))
        self.assertFalse(description_side_conflicts('Left tail lamp broken','Left taillight cracked'))

    def test_selector_matches_backend_and_no_placeholder(self):
        import re
        template=(Path(__file__).resolve().parents[1]/'templates'/'ai_workbench.html').read_text()
        select=template.split('<select id="photo-side">',1)[1].split('</select>',1)[0]
        self.assertEqual(set(re.findall(r'<option value="([^"]+)"',select)),set(PHOTO_LOCATIONS))
        trim=template.split('<input id="vehicle-configuration"',1)[1].split('>',1)[0]
        self.assertNotIn('placeholder=',trim)
