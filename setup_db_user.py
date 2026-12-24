"""One-time setup: create a READ-ONLY MySQL/MariaDB user that can only SELECT
the vendor tables (and only the non-sensitive columns) listed in config.py.

    python setup_db_user.py
"""
import pymysql

import config as C

# HR-change account (the HR tab): only these HR tables, and only reading employee names / phone numbers to find people
HR_GRANTS = {
    "applicants": "SELECT, INSERT, UPDATE",       # INSERT: a new candidate
    "hiring_posts": "SELECT, INSERT, UPDATE",     # INSERT: a new job post; UPDATE: open / close a job
    "staff": "SELECT, INSERT",
    "employment_progress": "SELECT, INSERT, UPDATE",
    "employee_layoff": "SELECT, INSERT",
    "attendance": "SELECT, INSERT, UPDATE",       # marking a staff member on leave
}


def grant_hr(cur, db: str, host: str) -> None:
    """Create the HR account if needed (never dropped: its rights on the other database stay) and grant it on db."""
    hr = f"'{C.HR_DB_USER}'@'{host}'"
    cur.execute(f"CREATE USER IF NOT EXISTS {hr} IDENTIFIED BY %s", (C.HR_DB_PASSWORD,))
    for table, rights in HR_GRANTS.items():
        cur.execute(f"GRANT {rights} ON `{db}`.`{table}` TO {hr}")
    cur.execute(f"GRANT SELECT (`id`, `name`, `phone_number`, `user_id`), INSERT (`user_id`, `name`, `phone_number`), "
                f"UPDATE (`name`, `phone_number`) ON `{db}`.`employees` TO {hr}")
    cur.execute(f"GRANT SELECT (`id`, `phone_number`, `user_type`), INSERT (`phone_number`, `user_type`, `status`), "
                f"UPDATE (`phone_number`) ON `{db}`.`users` TO {hr}")
    # the shop's name, address and map point for the WhatsApp message to a candidate
    cur.execute(f"GRANT SELECT (`id`, `business_name`, `address`, `geo_latitude`, `geo_longitude`) ON `{db}`.`vendors` TO {hr}")
    try:
        cur.execute(f"ALTER USER {hr} WITH MAX_STATEMENT_TIME {C.QUERY_TIMEOUT_S}")
    except pymysql.MySQLError:
        pass


def main() -> None:
    if C.DB_NAME != "ziddu_db" and C.DB_NAME == C.TEST_DB:
        raise SystemExit("This sets up ziddu_db (it re-creates the accounts). For the test copy run setup_test_db.py.")
    conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER,
                           password=C.ADMIN_PASSWORD, database=C.DB_NAME, autocommit=True)
    with conn.cursor() as cur:
        for host in ("localhost", "127.0.0.1"):
            user = f"'{C.DB_USER}'@'{host}'"
            cur.execute(f"DROP USER IF EXISTS {user}")
            cur.execute(f"CREATE USER {user} IDENTIFIED BY %s", (C.DB_PASSWORD,))
            for table, hidden in C.VENDOR_TABLES.items():
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
                    (C.DB_NAME, table))
                cols = [r[0] for r in cur.fetchall()]
                if not cols:
                    print(f"  ! table {table} not found, skipped")
                    continue
                allowed = [c for c in cols if c not in hidden]
                col_list = ", ".join(f"`{c}`" for c in allowed)
                cur.execute(f"GRANT SELECT ({col_list}) ON `{C.DB_NAME}`.`{table}` TO {user}")
            # needed for per-vendor scoping (session-private filtered copies)
            cur.execute(f"GRANT CREATE TEMPORARY TABLES ON `{C.DB_NAME}`.* TO {user}")
            try:   # MariaDB only; on MySQL the per-query time limit is set per session instead
                cur.execute(f"ALTER USER {user} WITH MAX_STATEMENT_TIME {C.QUERY_TIMEOUT_S}")
            except pymysql.MySQLError as e:
                print(f"  (query time limit not set for {user}: {e.args[-1]})")
            # the old OTP-login account is no longer needed (the Vendor App handles login): remove it
            cur.execute(f"DROP USER IF EXISTS 'vendor_slm_auth'@'{host}'")
            # menu-editing account: only menu_items and menu_categories
            w = f"'{C.WRITER_DB_USER}'@'{host}'"
            cur.execute(f"DROP USER IF EXISTS {w}")
            cur.execute(f"CREATE USER {w} IDENTIFIED BY %s", (C.WRITER_DB_PASSWORD,))
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{C.DB_NAME}`.`menu_items` TO {w}")
            cur.execute(f"GRANT SELECT, INSERT ON `{C.DB_NAME}`.`menu_categories` TO {w}")
            cur.execute(f"GRANT SELECT, INSERT ON `{C.DB_NAME}`.`offers` TO {w}")     # a new offer (Personal Secretary)
            # offer posters / videos (media_bridge.py): the shop's branding, read only
            cur.execute(f"GRANT SELECT (`id`, `user_id`, `business_name`, `email`, `logo_url`, `address`) "
                        f"ON `{C.DB_NAME}`.`vendors` TO {w}")
            cur.execute(f"GRANT SELECT (`id`, `phone_number`) ON `{C.DB_NAME}`.`users` TO {w}")
            if C.HR_EDIT_DB == C.DB_NAME:        # HR changes from the HR tab on this database
                grant_hr(cur, C.DB_NAME, host)
        cur.execute("FLUSH PRIVILEGES")
    print(f"Read-only user '{C.DB_USER}' ready with access to {len(C.VENDOR_TABLES)} vendor tables.")
    if C.HR_EDIT_DB == C.DB_NAME:
        print(f"HR-change user '{C.HR_DB_USER}' ready on {C.DB_NAME}.")


if __name__ == "__main__":
    main()
