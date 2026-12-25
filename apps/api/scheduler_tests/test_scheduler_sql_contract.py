from pathlib import Path
import unittest

SQL=(Path(__file__).resolve().parents[1]/'scheduler_migrations'/'0010_forward_scheduler_draft.sql').read_text()


class DormantSchedulerSqlContractTests(unittest.TestCase):
    def test_worker_role_proof_is_noinherit_and_rejects_extra_memberships(self):
        self.assertIn("AND NOT rolinherit",SQL)
        self.assertIn("NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=login_oid AND m.roleid=worker_oid AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option)",SQL)
        self.assertIn("EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=login_oid AND (m.roleid<>worker_oid OR m.admin_option OR m.inherit_option OR NOT m.set_option))",SQL)

    def test_owner_rights_and_capture_are_locked_and_pinned(self):
        self.assertIn('lock_active_forward_owner(srow.owner_id)',SQL)
        self.assertIn('FOR SHARE;',SQL)
        self.assertIn("'rights_until',grow.rights_until",SQL)
        self.assertIn("'retention_until',crow.retention_until",SQL)
        self.assertIn("jrow.request_fingerprint IS DISTINCT FROM fp",SQL)
        self.assertIn("lock_active_forward_owner(jrow.owner_id)",SQL)

    def test_missing_capture_has_bounded_backoff_and_terminal_pause(self):
        self.assertIn('missing_capture_attempts BETWEEN 0 AND 3',SQL)
        self.assertIn('now_at+make_interval(secs=>300*misses)',SQL)
        self.assertIn("pause_reason='capture_missing_after_retries'",SQL)
        self.assertIn("pause_reason='capture_invalid_expired_or_purged'",SQL)

    def test_payload_purge_is_one_way_operator_batched_and_derived_output_gated(self):
        self.assertIn('forward_capture_one_way_purge_guard',SQL)
        self.assertIn('LIMIT p_limit\n   FOR UPDATE OF c SKIP LOCKED',SQL)
        self.assertIn('SET payload=NULL,payload_purged_at=now_at',SQL)
        self.assertIn('TO trade_x_schema_owner',SQL)
        self.assertIn('derived_retention_permanent',SQL)
        self.assertIn('aggregate metrics only; raw payloads are not persistable',SQL)

    def test_aggregate_count_uses_postgres_supported_keys_function(self):
        self.assertNotIn('jsonb_object_length(',SQL)
        self.assertIn("(SELECT count(*) FROM jsonb_object_keys(p_result->'evaluation')) NOT BETWEEN 1 AND 10",SQL)

    def test_expiry_rechecked_after_capture_lock_and_before_exposure_or_insert(self):
        self.assertIn("FOR SHARE;\n now_at:=clock_timestamp();\n IF grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at THEN",SQL)
        self.assertIn("pause_reason='capture_rights_retention_or_lease_expired_before_return'",SQL)
        self.assertIn("SELECT c.* INTO crow FROM trade_x.forward_capture_snapshot c WHERE c.id=jrow.capture_id FOR SHARE;\n now_at:=clock_timestamp();",SQL)
        self.assertIn("IF jrow.lease_expires<=now_at THEN RAISE EXCEPTION 'expired lease'",SQL)


if __name__=='__main__':unittest.main()
