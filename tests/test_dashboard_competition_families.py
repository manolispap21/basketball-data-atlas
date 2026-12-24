import json
import tempfile
import unittest
from dashboard.services.competition_families import family_name
from dashboard.services.entity_catalog import EntityCatalog
from tests.test_dashboard_entity_catalog import fixture, counts


class CompetitionFamilyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.service = EntityCatalog(tmp.name)
        self.report = fixture()
        base = dict(gender='WOMEN', age='SENIOR', zone='EUROPE', type='CLUB', discipline='BASKETBALL')
        self.report['competitions'] = [
            dict(base, competition_id=1, name='EuroCup Women 2024-25', season='2025'),
            dict(base, competition_id=2, name='2025/2026 EuroCup Women', season='2026'),
            dict(base, competition_id=3, name='EuroCup Women Qualifiers 2025-26', season='2026'),
            dict(base, competition_id=4, name='EuroCup Women 2025-26', season='2026', gender='MEN'),
            dict(base, competition_id=5, name='EuroCup Women 2025-26', season='2026', age='U18'),
        ]
        self.publish()

    def publish(self):
        counts(self.report)
        p = self.service.path; p.parent.mkdir(parents=True, exist_ok=True)
        t = p.with_suffix('.tmp'); t.write_text(json.dumps(self.report), encoding='utf-8'); t.replace(p)

    def family(self, cid=1):
        # Edition facet remains available, independently of derived families.
        self.service.search()
        return self.service._index['competition_fields'][cid]['competition_family']

    def test_select_family_then_season(self):
        key = self.family()
        self.assertEqual(key, self.family(2))
        self.assertEqual(self.service.search(kind='competitions', filters={'competition_family':key}).total, 2)
        for season, cid in [('2025',1),('2026',2)]:
            r = self.service.search(kind='competitions', filters={'competition_family':key,'season':season})
            self.assertEqual([e.path for e in r.entries], [f'/competitions/{cid}'])
        self.assertEqual(self.service.search(kind='competitions', filters={'competition_family':key,'season':'2026','competition_id':'1'}).total,0)

    def test_players_teams_games_preserve_exact_ids(self):
        key = self.family()
        r = self.service.search(kind='players', filters={'competition_family':key,'season':'2026'})
        self.assertEqual([e.path for e in r.entries], ['/players/2/6/7'])
        for kind in ('teams','games'):
            self.assertEqual(self.service.search(kind=kind, filters={'competition_family':key}).total,1)
        self.assertEqual(self.service.detail('players',(1,5,7))[1].ids,(1,5,7))

    def test_distinct_qualifiers_gender_age(self):
        self.assertEqual(len({self.family(i) for i in (1,3,4,5)}),4)
        choices = self.service.search().family_choices
        self.assertEqual(len(choices),4)
        self.assertEqual(len({label for _,label in choices}),4)

    def test_year_removal_only_with_metadata(self):
        for name,season,expected in [
            ('EuroCup Women (2025–26)','2026','EuroCup Women'),
            ('FIBA U18 EuroBasket 2025 Division B','2025','FIBA U18 EuroBasket Division B'),
            ('EuroCup Women 2025','2024','EuroCup Women 2025'),
            ('World Cup 2027 Qualifiers','2026','World Cup 2027 Qualifiers'),
            ('EuroCup Women 2025','', 'EuroCup Women 2025'),
            ('EuroCup Women 1999-00','2000','EuroCup Women'),
        ]:
            with self.subTest(name=name): self.assertEqual(family_name(name,season),expected)

    def test_missing_or_conflicting_metadata_not_grouped(self):
        self.report['competitions'][0]['gender_conflicting_values'] = '["MEN", "WOMEN"]'
        self.publish(); self.assertNotEqual(self.family(1),self.family(2))
        for row in self.report['competitions'][:2]:
            row.pop('name'); row['code']='SAME'
        self.publish(); self.assertNotEqual(self.family(1),self.family(2))

    def test_catalog_refresh_and_stable_family_key(self):
        key=self.family(); self.report['competitions'].reverse(); self.publish()
        self.assertEqual(key,self.family())
        self.report['competitions'][0]['name']='Changed'; self.publish()
        self.assertEqual(key,self.family())
        self.assertIn(key,dict(self.service.search().family_choices))
