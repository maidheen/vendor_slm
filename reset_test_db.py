"""Make the test copy (ziddu_test) a fresh copy of ziddu_db again. ziddu_db is only read (mysqldump), never changed.

    python reset_test_db.py
"""
import os
import subprocess
import sys
import tempfile

import config as C

MYSQL_BIN = os.getenv("SLM_MYSQL_BIN", r"C:\xampp\mysql\bin")
SOURCE = "ziddu_db"


def main() -> None:
    test = C.TEST_DB
    if test == SOURCE:
        sys.exit("The test copy must not be ziddu_db.")
    auth = [f"-u{C.ADMIN_USER}"] + ([f"-p{C.ADMIN_PASSWORD}"] if C.ADMIN_PASSWORD else [])
    dump = os.path.join(tempfile.gettempdir(), "ziddu_test_reset.sql")
    with open(dump, "wb") as f:
        subprocess.run([os.path.join(MYSQL_BIN, "mysqldump.exe"), *auth, "--single-transaction", "--routines", "--triggers",
                        "--events", SOURCE], stdout=f, check=True)
    mysql = os.path.join(MYSQL_BIN, "mysql.exe")
    subprocess.run([mysql, *auth, "-e", f"DROP DATABASE IF EXISTS `{test}`; "
                    f"CREATE DATABASE `{test}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"], check=True)
    with open(dump, "rb") as f:
        subprocess.run([mysql, *auth, test], stdin=f, check=True)
    os.remove(dump)
    print(f"{test} is a fresh copy of {SOURCE} again.")


if __name__ == "__main__":
    main()
