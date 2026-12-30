"""Contract tests against the pinned application auth and store modules.

Uses an inert transport mock; SQL policies require separate PostgreSQL tests.
"""
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreUnavailable
from app.strategy_lab import manual_registry as m

class TestManualRegistry(TestCase):
    def setUp(self):
        self.principal = AuthenticatedPrincipal(uuid4(), bytes(range(32)))
        self.instrument_id = uuid4()
        self.instrument = dict(id=str(self.instrument_id), label="COT Eur", group_label="Trimestrali", cadence_unit="month", cadence_every=3, fields=[dict(key="net", label="Net", unit="contracts")])
        self.observation = dict(id=str(uuid4()), reference_at="2026-07-14T20:00:00Z", external_available_at="2026-07-17T15:30:00-04:00", expected_revision=0, quality="accepted", provenance="CFTC • manual entry", values={"net":"1234567890123456789.123456789012"})

    @patch.object(m, "_run_one")
    def test_pinned_principal_and_instrument_bound(self, call):
        call.return_value = {"doc":{"id":str(self.instrument_id)}}
        self.assertEqual(m.create_instrument(self.principal,self.instrument),call.return_value["doc"])
        sql, args = call.call_args.args
        self.assertIn("trade_x.create_my_manual_instrument",sql)
        self.assertEqual(args[:7],(self.principal.session_hash,self.principal.owner_id,self.instrument_id,"COT Eur","Trimestrali","month",3))
        self.assertEqual(args[7],'[{"key":"net","label":"Net","unit":"contracts"}]')

    @patch.object(m, "_run_one")
    def test_client_cannot_inject_owner_or_times(self, call):
        for key in ["recorded_at", "owner_id", "publication_at", "effective_at", "revision", "instrument_id"]:
            with self.subTest(key=key),self.assertRaises(ValidationError):
                m.append_observation(self.principal,self.instrument_id,self.observation|{key:"fake"})
        with self.assertRaises(ValidationError):
            m.create_instrument(self.principal,self.instrument|{"owner_id":str(uuid4())})
        with self.assertRaises(TypeError):
            m.list_instruments({"owner_id":self.principal.owner_id})
        call.assert_not_called()

    @patch.object(m, "_run_one")
    def test_external_time_preserved_db_supplies_receipt(self, call):
        call.return_value = {"doc":{"recorded_at":"db-only"}}
        self.assertEqual(m.append_observation(self.principal,self.instrument_id,self.observation),{"recorded_at":"db-only"})
        sql, args = call.call_args.args
        self.assertIn("trade_x.append_my_manual_observation",sql)
        self.assertEqual(args[:4],(self.principal.session_hash,self.principal.owner_id,UUID(self.observation["id"]),self.instrument_id))
        self.assertEqual(args[4],datetime(2026,7,14,20,tzinfo=timezone.utc))
        self.assertEqual(args[5],datetime(2026,7,17,19,30,tzinfo=timezone.utc))
        self.assertEqual(args[-1],'{"net":"1234567890123456789.123456789012"}')

    @patch.object(m, "_run_one")
    def test_snapshot_bounds_auth_and_no_material_error(self, call):
        call.return_value={"doc":{"current":None,"previous":None}}
        self.assertEqual(m.get_snapshot(self.principal,self.instrument_id),call.return_value["doc"])
        self.assertEqual(call.call_args.args[1][-2:],(self.instrument_id,None))
        with self.assertRaises(ValueError):
            m.get_snapshot(self.principal,self.instrument_id,"2026-07-14")
        call.return_value={"doc":None}
        with self.assertRaises(StoreUnavailable):
            m.list_instruments(self.principal)

    def test_invalid_instants_values_and_revision(self):
        for value in [float("inf"),5,True,"NaN","-Infinity","1e4","02","3.1234567890123","12345678901234567890","1\n",None]:
            with self.subTest(value=value),self.assertRaises(ValidationError):
                m.ManualObservationInput.model_validate(self.observation|{"values":{"net":value}})
        for key,value in [("reference_at","2026-07-14T00:00:00"),("external_available_at","2026-07-13T00:00:00Z"),("reference_at",1784230000),("expected_revision",True),("expected_revision","1"),("provenance","  "),("quality","confirmed")]:
            with self.subTest(key=key),self.assertRaises(ValidationError):
                m.ManualObservationInput.model_validate(self.observation|{key:value})
        self.assertIsNone(m.ManualObservationInput.model_validate(self.observation|{"quality":"rejected","values":{"net":None}}).values["net"])

    def test_duplicate_fields_and_custom_intervals(self):
        with self.assertRaises(ValidationError):
            m.ManualInstrumentInput.model_validate(self.instrument|{"fields":self.instrument["fields"]*2})
        for unit,every in [("day",1),("week",1),("month",1),("month",2),("month",3),("year",1)]:
            self.assertEqual(m.ManualInstrumentInput.model_validate(self.instrument|{"cadence_unit":unit,"cadence_every":every}).cadence_every,every)
        with self.assertRaises(ValidationError):
            m.ManualInstrumentInput.model_validate(self.instrument|{"cadence_every":367})

    def test_weekly_alert_draft_not_dispatch(self):
        draft=dict(target_kind="manual_instrument",target_id=self.instrument_id,cadence_unit="week",cadence_every=1,timezone="Europe/Rome",wall_time="09:30",local_weekday=3)
        self.assertEqual(m.ManualInstrumentAlertDraft.model_validate(draft).local_weekday,3)
        for key,value in [("target_kind","external_channel"),("local_weekday",None),("local_day",2),("timezone","undefined/no"),("wall_time","25:30"),("dispatch",True)]:
            with self.subTest(key=key),self.assertRaises(ValidationError):
                m.ManualInstrumentAlertDraft.model_validate(draft|{key:value})

    @patch.object(m, "_run_one")
    def test_strict_shared_timestamp_boundary_no_transport(self, call):
        malformed=(
            "2026-07-14T20:00:00+00:60",
            "2026-07-14T20:00:00+01:99",
            "2026-07-14T20:00:00-00:00",
            "2026-07-14T20:00:00+24:00",
            "0001-01-01T00:00:00+00:01",
            "9999-12-31T23:59:59-00:01",
            "2026-02-30T00:00:00Z",
            "2026-07-14T24:00:00Z",
            "2026-07-14 20:00:00Z",
            "2026-07-14T20:00:00.1234567Z",
        )
        for value in malformed:
            for field in ("reference_at","external_available_at"):
                with self.subTest(field=field,value=value),self.assertRaises(ValidationError):
                    m.ManualObservationInput.model_validate(self.observation|{field:value})
                with self.subTest(adapter=field,value=value),self.assertRaises(ValidationError):
                    m.append_observation(self.principal,self.instrument_id,self.observation|{field:value})
            with self.subTest(cutoff=value),self.assertRaises(ValueError):
                m.get_snapshot(self.principal,self.instrument_id,value)
        call.assert_not_called()

    @patch.object(m, "_run_one")
    def test_valid_offset_microseconds_normalized_exactly(self, call):
        call.return_value={"doc":{"current":None,"previous":None}}
        value="2026-07-17T15:30:00.123456-04:00"
        expected=datetime(2026,7,17,19,30,0,123456,tzinfo=timezone.utc)
        self.assertEqual(m.ManualObservationInput.model_validate(self.observation|{"external_available_at":value}).external_available_at,expected)
        m.get_snapshot(self.principal,self.instrument_id,value)
        self.assertEqual(call.call_args.args[1][-1],expected)
