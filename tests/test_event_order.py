import unittest
from copy import deepcopy
from processing.event_order import inspect_event_order
from processing.parsers import parse_game
from processing.table_schema import canonical
from tests.test_team_detail_mapping import fixture

def legacy():
    raw = fixture()
    events = [dict(Id=str(i), Time=f"{10-i}:0", GT=0, order=None, ac="TIMO")
              for i in range(1,7)]
    raw["playByPlay"]["items"] = {"Q1":{"items": list(reversed(events))}}
    return raw

class EventOrderTests(unittest.TestCase):
    def test_numeric_id_recovery_and_source_trace(self):
        raw=legacy(); original=deepcopy(raw)
        ordered, info=inspect_event_order(raw)
        self.assertEqual(info["order_status"],"INFERRED_NUMERIC_ID")
        self.assertEqual(info["clock_increases_before"],5)
        self.assertEqual(info["clock_increases_after"],0)
        self.assertEqual([i for i,e in ordered["Q1"]],[6,5,4,3,2,1])
        self.assertEqual(raw,original)
        table=parse_game(raw)["pbp"]
        self.assertEqual(table.action_id.tolist(),list("123456"))
        self.assertEqual(table.source_period_index.tolist(),[6,5,4,3,2,1])
        self.assertEqual(table.event_index.tolist(),[1,2,3,4,5,6])
        self.assertEqual(len(canonical(table)),6)
    def test_duplicate_ids_abstain(self):
        raw=legacy(); rows=raw["playByPlay"]["items"]["Q1"]["items"]
        rows[1]["Id"]=rows[0]["Id"]
        order, info=inspect_event_order(raw)
        self.assertEqual(info["order_status"],"SOURCE_REVIEW")
        self.assertEqual([e for _,e in order["Q1"]],rows)
    def test_real_timestamp_abstain(self):
        raw=legacy(); raw["playByPlay"]["items"]["Q1"]["items"][0]["GT"]=1000
        self.assertEqual(inspect_event_order(raw)[1]["order_status"],"SOURCE_REVIEW")
    def test_explicit_order_abstain(self):
        raw=legacy();raw["playByPlay"]["items"]["Q1"]["items"][0]["order"]=1
        self.assertEqual(inspect_event_order(raw)[1]["order_status"],"SOURCE_REVIEW")
    def test_small_clock_correction_preserves_source(self):
        raw=legacy(); rows=raw["playByPlay"]["items"]["Q1"]["items"]
        rows.reverse();rows[2],rows[3]=rows[3],rows[2]
        order,info=inspect_event_order(raw)
        self.assertEqual(info["order_status"],"SOURCE")
        self.assertEqual([e for _,e in order["Q1"]],rows)
    def test_out_of_range_no_clamp(self):
        raw=legacy();rows=raw["playByPlay"]["items"]["Q1"]["items"]
        rows[0]["Time"]="12:0"
        order,info=inspect_event_order(raw)
        self.assertEqual(info["order_status"],"SOURCE_REVIEW")
        self.assertEqual(info["out_of_range_clocks"],1)
        self.assertEqual(order["Q1"][0][1]["Time"],"12:0")
    def test_id_sort_must_be_monotone(self):
        raw=legacy();rows=raw["playByPlay"]["items"]["Q1"]["items"]
        rows[0]["Id"],rows[1]["Id"]=rows[1]["Id"],rows[0]["Id"]
        self.assertEqual(inspect_event_order(raw)[1]["order_status"],"SOURCE_REVIEW")
    def test_same_clock_resolved_by_numeric_id(self):
        raw=legacy(); rows=raw["playByPlay"]["items"]["Q1"]["items"]
        rows[1]["Time"]=rows[0]["Time"]
        order,info=inspect_event_order(raw)
        self.assertEqual(info["order_status"],"INFERRED_NUMERIC_ID")
        self.assertEqual([e["Id"] for _,e in order["Q1"]],list("123456"))
    def test_empty(self):
        raw=legacy();raw["playByPlay"]["items"]={}
        self.assertEqual(inspect_event_order(raw)[1]["order_status"],"SOURCE")
