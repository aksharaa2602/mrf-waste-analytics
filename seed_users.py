
import getpass

import bcrypt
from database import get_connection


def create_user(email, full_name, organization_name):
    password = getpass.getpass(
        f"Set a test password for {email}: "
    )

    if not password:
        print("Password cannot be empty.")
        return

    if len(password.encode("utf-8")) > 72:
        print("Password is too long for bcrypt.")
        return

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt()
    ).decode("utf-8")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT organization_id
                FROM organizations
                WHERE name = %s
                """,
                (organization_name,)
            )
            organization = cur.fetchone()

            if organization is None:
                print("Organization not found.")
                return

            cur.execute(
                """
                INSERT INTO users (
                    organization_id,
                    email,
                    password_hash,
                    full_name
                )
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (email) DO NOTHING
                RETURNING user_id
                """,
                (
                    organization[0],
                    email,
                    password_hash,
                    full_name
                )
            )

            result = cur.fetchone()

            if result:
                print(f"Created user: {email}")
            else:
                print(f"User already exists: {email}")


create_user(
    "owner.ecogreen@example.test",
    "EcoGreen Test Owner",
    "EcoGreen Recycling Pvt Ltd"
)

create_user(
    "owner.bluecycle@example.test",
    "BlueCycle Test Owner",
    "BlueCycle Waste Solutions"
)
