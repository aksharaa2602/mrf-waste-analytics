from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from fastapi import Depends,HTTPException
from auth import router, get_current_user
from fastapi import FastAPI
from database import get_connection
from uuid import UUID
from typing import Literal
from ingestion import router as ingestion_router

app = FastAPI(title="MRF Waste Analytics API")


@app.get("/")
def home():
    return {"message": "MRF Backend is running!"}


@app.get("/health")
def health():
    return {"status": "healthy"}



app.include_router(router)


@app.get("/facilities")
def list_facilities(user=Depends(get_current_user)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT facility_id, name
                FROM facilities
                WHERE organization_id = %s
                  AND is_active = TRUE
                ORDER BY name
                """,
                (user["organization_id"],)
            )
            rows = cur.fetchall()

    return [
        {
            "facility_id": str(row[0]),
            "name": row[1]
        }
        for row in rows
    ]

from uuid import UUID

from fastapi import HTTPException


@app.get("/facilities/{facility_id}")
def get_facility(
    facility_id: UUID,
    user=Depends(get_current_user)
):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT facility_id, name
                FROM facilities
                WHERE facility_id = %s
                  AND organization_id = %s
                  AND is_active = TRUE
                """,
                (
                    facility_id,
                    user["organization_id"]
                )
            )
            facility = cur.fetchone()

    if facility is None:
        raise HTTPException(
            status_code=404,
            detail="Facility not found"
        )

    return {
        "facility_id": str(facility[0]),
        "name": facility[1]
    }

@app.get("/facilities/{facility_id}/overview")
def facility_overview(
    facility_id: UUID,
    start_date: date,
    end_date: date,
    user=Depends(get_current_user)
):
    if start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="start_date must not exceed end_date"
        )

    ist = ZoneInfo("Asia/Kolkata")

    start_at = datetime.combine(
        start_date, time.min, tzinfo=ist
    )

    end_at = datetime.combine(
        end_date + timedelta(days=1),
        time.min,
        tzinfo=ist
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT facility_id
                FROM facilities
                WHERE facility_id = %s
                  AND organization_id = %s
                  AND is_active = TRUE
                """,
                (facility_id, user["organization_id"])
            )

            if cur.fetchone() is None:
                raise HTTPException(
                    status_code=404,
                    detail="Facility not found"
                )

            cur.execute(
                """
                SELECT
                    COALESCE(SUM(m.item_count), 0),
                    COALESCE(SUM(m.estimated_mass_kg), 0),
                    COALESCE(SUM(m.estimated_mass_kg)
                        FILTER (
                            WHERE c.stream_type = 'infeed'
                        ), 0),
                    COALESCE(SUM(m.estimated_mass_kg)
                        FILTER (
                            WHERE c.stream_type = 'outfeed'
                        ), 0)
                FROM material_metrics m
                JOIN cameras c
                  ON m.camera_id = c.camera_id
                 AND m.organization_id = c.organization_id
                 AND m.facility_id = c.facility_id
                WHERE m.facility_id = %s
                  AND m.organization_id = %s
                  AND m.chunk_start_at >= %s
                  AND m.chunk_start_at < %s
                """,
                (
                    facility_id,
                    user["organization_id"],
                    start_at,
                    end_at
                )
            )

            totals = cur.fetchone()

            cur.execute(
                """
                SELECT mc.material_name
                FROM material_metrics m
                JOIN material_categories mc
                  ON m.material_category_id =
                     mc.material_category_id
                WHERE m.facility_id = %s
                  AND m.organization_id = %s
                  AND m.chunk_start_at >= %s
                  AND m.chunk_start_at < %s
                GROUP BY
                    mc.material_category_id,
                    mc.material_name
                HAVING SUM(m.estimated_mass_kg) IS NOT NULL
                ORDER BY
                    SUM(m.estimated_mass_kg) DESC,
                    mc.material_name
                LIMIT 1
                """,
                (
                    facility_id,
                    user["organization_id"],
                    start_at,
                    end_at
                )
            )

            top_material = cur.fetchone()

    item_count = int(totals[0])
    total_mass = float(totals[1])
    infeed_mass = float(totals[2])
    outfeed_mass = float(totals[3])

    recovery_rate = (
        round(outfeed_mass / infeed_mass * 100, 2)
        if infeed_mass > 0 else None
    )

    return {
        "facility_id": str(facility_id),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "total_item_count": item_count,
        "total_estimated_mass_kg": total_mass,
        "infeed_mass_kg": infeed_mass,
        "outfeed_mass_kg": outfeed_mass,
        "recovery_rate_percent": recovery_rate,
        "top_material": (
            top_material[0] if top_material else None
        )
    }

@app.get("/facilities/{facility_id}/material-mix")
def material_mix(
    facility_id: UUID,
    start_date: date,
    end_date: date,
    stream_type: Literal["all", "infeed", "outfeed"] = "all",
    user=Depends(get_current_user)
):
    if start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="start_date must not exceed end_date"
        )

    ist = ZoneInfo("Asia/Kolkata")

    start_at = datetime.combine(
        start_date, time.min, tzinfo=ist
    )

    end_at = datetime.combine(
        end_date + timedelta(days=1),
        time.min, tzinfo=ist
    )

    with get_connection() as conn:
        with conn.cursor() as cur:

            # Check that the user owns the facility
            cur.execute(
                """
                SELECT facility_id
                FROM facilities
                WHERE facility_id = %s
                  AND organization_id = %s
                  AND is_active = TRUE
                """,
                (facility_id, user["organization_id"])
            )

            if cur.fetchone() is None:
                raise HTTPException(
                    status_code=404,
                    detail="Facility not found"
                )

            # Calculate statistics for every material
            cur.execute(
                """
                SELECT
                    mc.material_name,
                    SUM(m.item_count) AS item_count,
                    SUM(m.estimated_mass_kg) AS mass_kg,
                    SUM(
                        m.item_count * m.avg_confidence
                    ) / NULLIF(
                        SUM(m.item_count) FILTER (
                            WHERE m.avg_confidence IS NOT NULL
                        ), 0
                    ) AS avg_confidence,
                    MIN(m.min_confidence) AS min_confidence
                FROM material_metrics m
                JOIN cameras c
                  ON m.camera_id = c.camera_id
                 AND m.organization_id = c.organization_id
                 AND m.facility_id = c.facility_id
                JOIN material_categories mc
                  ON m.material_category_id =
                     mc.material_category_id
                JOIN inference_jobs j
                  ON m.job_id = j.job_id
                 AND m.organization_id = j.organization_id
                WHERE m.facility_id = %s
                  AND m.organization_id = %s
                  AND m.chunk_start_at >= %s
                  AND m.chunk_start_at < %s
                  AND j.status = 'success'
                  AND (
                      %s = 'all'
                      OR c.stream_type::text = %s
                  )
                GROUP BY
                    mc.material_category_id,
                    mc.material_name
                ORDER BY
                    SUM(m.estimated_mass_kg) DESC NULLS LAST,
                    mc.material_name
                """,
                (
                    facility_id,
                    user["organization_id"],
                    start_at,
                    end_at,
                    stream_type,
                    stream_type
                )
            )

            rows = cur.fetchall()

    total_mass = sum(
        (row[2] for row in rows if row[2] is not None),
        start=0
    )

    materials = []

    for row in rows:
        mass = row[2]

        mass_share = (
            round(float(mass / total_mass * 100), 2)
            if mass is not None and total_mass > 0
            else None
        )

        materials.append({
            "material_name": row[0],
            "item_count": int(row[1]),
            "estimated_mass_kg": (
                float(mass) if mass is not None else None
            ),
            "mass_share_percent": mass_share,
            "avg_confidence": (
                round(float(row[3]), 3)
                if row[3] is not None else None
            ),
            "min_confidence": (
                float(row[4])
                if row[4] is not None else None
            )
        })

    return {
        "facility_id": str(facility_id),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "stream_type": stream_type,
        "total_estimated_mass_kg": float(total_mass),
        "materials": materials
    }

@app.get("/facilities/{facility_id}/throughput")
def throughput_trends(
    facility_id: UUID,
    start_date: date,
    end_date: date,
    interval: Literal["hourly", "daily"] = "hourly",
    user=Depends(get_current_user)
):
    if start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="start_date must not exceed end_date"
        )

    ist = ZoneInfo("Asia/Kolkata")

    start_at = datetime.combine(
        start_date, time.min, tzinfo=ist
    )

    end_at = datetime.combine(
        end_date + timedelta(days=1),
        time.min, tzinfo=ist
    )

    # Validated values only
    bucket_unit = {
        "hourly": "hour",
        "daily": "day"
    }[interval]

    with get_connection() as conn:
        with conn.cursor() as cur:

            # Verify facility ownership
            cur.execute(
                """
                SELECT facility_id
                FROM facilities
                WHERE facility_id = %s
                  AND organization_id = %s
                  AND is_active = TRUE
                """,
                (facility_id, user["organization_id"])
            )

            if cur.fetchone() is None:
                raise HTTPException(
                    status_code=404,
                    detail="Facility not found"
                )

            # Aggregate throughput into IST buckets
            cur.execute(
                """
                SELECT
                    date_trunc(
                        %s::text,
                        m.chunk_start_at
                            AT TIME ZONE 'Asia/Kolkata'
                    ) AS time_bucket,

                    COALESCE(SUM(m.item_count)
                        FILTER (
                            WHERE c.stream_type = 'infeed'
                        ), 0) AS infeed_items,

                    COALESCE(SUM(m.item_count)
                        FILTER (
                            WHERE c.stream_type = 'outfeed'
                        ), 0) AS outfeed_items,

                    COALESCE(SUM(m.estimated_mass_kg)
                        FILTER (
                            WHERE c.stream_type = 'infeed'
                        ), 0) AS infeed_mass_kg,

                    COALESCE(SUM(m.estimated_mass_kg)
                        FILTER (
                            WHERE c.stream_type = 'outfeed'
                        ), 0) AS outfeed_mass_kg

                FROM material_metrics m

                JOIN cameras c
                  ON m.camera_id = c.camera_id
                 AND m.organization_id = c.organization_id
                 AND m.facility_id = c.facility_id

                JOIN inference_jobs j
                  ON m.job_id = j.job_id
                 AND m.organization_id = j.organization_id

                WHERE m.facility_id = %s
                  AND m.organization_id = %s
                  AND m.chunk_start_at >= %s
                  AND m.chunk_start_at < %s
                  AND j.status = 'success'

                GROUP BY time_bucket
                ORDER BY time_bucket ASC
                """,
                (
                    bucket_unit,
                    facility_id,
                    user["organization_id"],
                    start_at,
                    end_at
                )
            )

            rows = cur.fetchall()

    trends = []

    for row in rows:
        bucket_ist = row[0].replace(tzinfo=ist)

        trends.append({
            "time_bucket_ist": bucket_ist.isoformat(),
            "infeed_item_count": int(row[1]),
            "outfeed_item_count": int(row[2]),
            "infeed_mass_kg": float(row[3]),
            "outfeed_mass_kg": float(row[4])
        })

    return {
        "facility_id": str(facility_id),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "interval": interval,
        "trends": trends
    }

@app.get("/facilities/{facility_id}/health")
def facility_health(
    facility_id: UUID,
    user=Depends(get_current_user)
):
    now_utc = datetime.now(timezone.utc)
    five_minutes_ago = now_utc - timedelta(minutes=5)
    last_24_hours = now_utc - timedelta(hours=24)

    with get_connection() as conn:
        with conn.cursor() as cur:

            # Verify that this facility belongs to the user
            cur.execute(
                """
                SELECT facility_id
                FROM facilities
                WHERE facility_id = %s
                  AND organization_id = %s
                  AND is_active = TRUE
                """,
                (facility_id, user["organization_id"])
            )

            if cur.fetchone() is None:
                raise HTTPException(
                    status_code=404,
                    detail="Facility not found"
                )

            # Retrieve the facility cameras
            cur.execute(
                """
                SELECT
                    camera_id,
                    name,
                    stream_type,
                    is_active,
                    last_heartbeat_at
                FROM cameras
                WHERE facility_id = %s
                  AND organization_id = %s
                ORDER BY name
                """,
                (facility_id, user["organization_id"])
            )

            camera_rows = cur.fetchall()

            # Retrieve inference failures from the last 24h
            cur.execute(
                """
                SELECT
                    j.job_id,
                    c.name AS camera_name,
                    j.error_message,
                    j.inference_duration_ms,
                    j.updated_at
                FROM inference_jobs j
                JOIN cameras c
                  ON j.camera_id = c.camera_id
                 AND j.organization_id = c.organization_id
                WHERE c.facility_id = %s
                  AND j.organization_id = %s
                  AND j.status = 'failed'
                  AND j.updated_at >= %s
                  AND j.updated_at <= %s
                ORDER BY j.updated_at DESC
                LIMIT 100
                """,
                (
                    facility_id,
                    user["organization_id"],
                    last_24_hours,
                    now_utc
                )
            )

            failure_rows = cur.fetchall()

    cameras = []

    for row in camera_rows:
        camera_id, name, stream, active, heartbeat = row

        is_online = (
            active
            and heartbeat is not None
            and five_minutes_ago <= heartbeat <= now_utc
        )

        cameras.append({
            "camera_id": str(camera_id),
            "name": name,
            "stream_type": str(stream),
            "is_active": active,
            "last_heartbeat_at": (
                heartbeat.isoformat()
                if heartbeat else None
            ),
            "status": "online" if is_online else "offline"
        })

    failures = []

    for row in failure_rows:
        failures.append({
            "job_id": str(row[0]),
            "camera_name": row[1],
            "error_message": row[2],
            "inference_duration_ms": row[3],
            "updated_at": row[4].isoformat()
        })

    return {
        "facility_id": str(facility_id),
        "checked_at": now_utc.isoformat(),
        "total_cameras": len(cameras),
        "online_cameras": sum(
            c["status"] == "online" for c in cameras
        ),
        "offline_cameras": sum(
            c["status"] == "offline" for c in cameras
        ),
        "cameras": cameras,
        "recent_inference_failures": failures
    }
app.include_router(ingestion_router)
app.include_router(router)




