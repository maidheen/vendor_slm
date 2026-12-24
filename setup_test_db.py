"""Test copy setup: give the assistant's accounts access to the TEST database (ziddu_test) and create the HR-change
account. Only ADDS grants for the test copy: the accounts' rights on ziddu_db are not touched.

    python setup_test_db.py
"""
import pymysql

import config as C
from setup_db_user import grant_hr

TEST_DB = C.TEST_DB


def main() -> None:
    if TEST_DB == C.DB_NAME == "ziddu_db" or TEST_DB == "ziddu_db":
        raise SystemExit("SLM_TEST_DB must be the test copy, not ziddu_db.")
    conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD, autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name = %s", (TEST_DB,))
        if not cur.fetchone()[0]:
            raise SystemExit(f"Database {TEST_DB} does not exist. Create the copy first.")
        for host in ("localhost", "127.0.0.1"):
            reader, writer = f"'{C.DB_USER}'@'{host}'", f"'{C.WRITER_DB_USER}'@'{host}'"
            for table, hidden in C.VENDOR_TABLES.items():
                cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
                            "ORDER BY ordinal_position", (TEST_DB, table))
                cols = [r[0] for r in cur.fetchall() if r[0] not in hidden]
                if cols:
                    cur.execute(f"GRANT SELECT ({', '.join(f'`{c}`' for c in cols)}) ON `{TEST_DB}`.`{table}` TO {reader}")
            cur.execute(f"GRANT CREATE TEMPORARY TABLES ON `{TEST_DB}`.* TO {reader}")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{TEST_DB}`.`menu_items` TO {writer}")
            cur.execute(f"GRANT SELECT, INSERT ON `{TEST_DB}`.`menu_categories` TO {writer}")
            cur.execute(f"GRANT SELECT, INSERT ON `{TEST_DB}`.`offers` TO {writer}")
            grant_hr(cur, TEST_DB, host)        # adds the test copy; the HR rights on ziddu_db stay
        cur.execute("FLUSH PRIVILEGES")
    print(f"Test database {TEST_DB} ready: reading, menu changes and HR changes ({C.HR_DB_USER}).")


if __name__ == "__main__":
    main()
