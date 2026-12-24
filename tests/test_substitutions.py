import unittest
import pandas as pd
from reconstruction.substitutions import normalize_substitutions, SubstitutionError


def events(spec, system='OVR'):
    rows = []
    for index, (code, side, p1, p2, direction, period, clock) in enumerate(spec, 1):
        rows.append(dict(game_id=1, competition_id=2, statistic_system=system,
                         period_number=period, clock_seconds=clock, event_index=index,
                         action_code=code, team_side=side, player_id=p1,
                         player2_id=p2, sub_direction=direction))
    return pd.DataFrame(rows)


class SubstitutionTests(unittest.TestCase):
    def test_double_separate(self):
        p = events([('SUBST','A',1,None,'OUT',1,383), ('SUBST','A',2,None,'OUT',1,383),
                    ('SUBST','A',6,None,'IN',1,383), ('SUBST','A',7,None,'IN',1,383)], 'FLS')
        t, = normalize_substitutions(p)
        self.assertEqual((t.players_in,t.players_out,t.source_event_indices), ((6,7),(1,2),(1,2,3,4)))

    def test_separate_reentry_same_clock(self):
        p = events([('SUBST','A',1,None,'OUT',1,383), ('SUBST','A',6,None,'IN',1,383),
                    ('SUBST','A',7,None,'IN',1,383), ('SUBST','A',6,None,'OUT',1,383)], 'FLS')
        t = normalize_substitutions(p)
        self.assertEqual([x.source_event_indices for x in t], [(1,2),(3,4)])
        self.assertEqual(t[1].players_out, (6,))

    def test_paired_sequence_same_clock(self):
        p = events([('SUBST','B',6,1,'IN',3,17), ('SUBST','B',1,6,'IN',3,17),
                    ('FT','B',1,None,None,3,17), ('SUBST','B',6,1,'IN',3,17)])
        t = normalize_substitutions(p)
        self.assertEqual([x.source_event_indices for x in t], [(1,), (2,), (4,)])
        self.assertEqual(t[1].players_out, (6,))

    def test_separate_ovr_and_period_boundary(self):
        p = events([('SUBST','A',1,None,'OUT',2,600), ('SUBST','A',6,None,'IN',2,600),
                    ('STARTP',None,None,None,None,2,600)])
        t, = normalize_substitutions(p)
        self.assertEqual((t.period_number,t.clock_seconds,t.encoding),(2,600,'separate'))

    def test_no_cross_free_throw(self):
        p = events([('SUBST','A',1,None,'OUT',1,20), ('FT','B',5,None,None,1,20),
                    ('SUBST','A',6,None,'IN',1,20)])
        with self.assertRaises(SubstitutionError): normalize_substitutions(p)

    def test_overtime_and_reverse_clock(self):
        p = events([('SUBST','A',6,1,'IN',5,200), ('SUBST','A',1,6,'IN',5,201)])
        self.assertEqual([x.clock_seconds for x in normalize_substitutions(p)], [200,201])
        p.loc[0,'clock_seconds']=301
        with self.assertRaises(SubstitutionError): normalize_substitutions(p)

    def test_reject_out_of_order(self):
        p = events([('SUBST','A',6,1,'IN',1,20), ('SUBST','A',1,6,'IN',1,20)])
        with self.assertRaises(SubstitutionError): normalize_substitutions(p.iloc[::-1])

    def test_paired_out(self):
        p = events([('SUBST','A',1,6,'OUT',1,20)])
        t, = normalize_substitutions(p)
        self.assertEqual((t.players_in,t.players_out),((6,),(1,)))

    def test_duplicate_and_unknown_direction(self):
        p = events([('SUBST','A',1,1,'IN',1,20)])
        with self.assertRaises(SubstitutionError): normalize_substitutions(p)
        p.loc[0,'sub_direction']='UNKNOWN'
        with self.assertRaises(SubstitutionError): normalize_substitutions(p)

    def test_empty(self):
        p = events([('FT','B',5,None,None,1,20)])
        self.assertEqual(normalize_substitutions(p.iloc[:0]), [])


if __name__ == '__main__':
    unittest.main()
