
import os
import secrets
from decimal import Decimal

from dotenv import load_dotenv
from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException
)
from pydantic import BaseModel, Field, model_validator
from typing import Literal
from uuid import UUID

from database import get_connection

load_dotenv()

router = APIRouter(tags=["GPU Inference"])

GPU_API_KEY = os.getenv("GPU_API_KEY")

if not GPU_API_KEY:
    raise RuntimeError("GPU_API_KEY is missing")


# Step A: Authenticate the GPU service
def verify_gpu_key(
    x_inference_key: str | None = Header(default=None)
):
    if (
        x_inference_key is None
        or not secrets.compare_digest(
            x_inference_key,
            GPU_API_KEY
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid GPU API key"
        )


# Step B: Define an individual material result
class MaterialDetection(BaseModel):
    material_name: str = Field(min_length=1)
    item_count: int = Field(ge=0, le=2147483647)
    avg_confidence: Decimal = Field(ge=0, le=1)
    min_confidence: Decimal = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_confidence(self):
        if self.min_confidence > self.avg_confidence:
            raise ValueError(
                "Minimum confidence cannot exceed average"
            )
        return self


# Step C: Define the GPU result request
class InferenceResult(BaseModel):
    status: Literal["success", "failed"]
    inference_duration_ms: int = Field(ge=0)
    error_message: str | None = None
    materials: list[MaterialDetection] = Field(
        default_factory=list,
        max_length=1000
    )

    @model_validator(mode="after")
    def validate_result(self):
        if self.status == "failed":
            if not self.error_message:
                raise ValueError(
                    "Failed jobs require an error message"
                )
            if self.materials:
                raise ValueError(
                    "Failed jobs cannot contain materials"
                )

        if self.status == "success":
            if self.error_message is not None:
                raise ValueError(
                    "Successful jobs cannot have errors"
                )

        names = [m.material_name for m in self.materials]

        if len(names) != len(set(names)):
            raise ValueError(
                "Duplicate material categories in one result"
            )

        return self


# Step D: Receive and save an inference result
@router.post(
    "/internal/inference-results/{job_id}",
    dependencies=[Depends(verify_gpu_key)]
)
def ingest_inference_result(
    job_id: UUID,
    result: InferenceResult
):
    inserted_metrics = 0

    with get_connection() as conn:
        with conn.cursor() as cur:

            # Lock the existing job during processing
            cur.execute(
                """
                SELECT
                    j.status,
                    j.organization_id,
                    j.model_version_id,
                    j.chunk_start_at,
                    j.chunk_end_at,
                    j.camera_id,
                    c.facility_id
                FROM inference_jobs j
                JOIN cameras c
                  ON j.camera_id = c.camera_id
                 AND j.organization_id = c.organization_id
                JOIN facilities f
                  ON c.facility_id = f.facility_id
                 AND c.organization_id = f.organization_id
                WHERE j.job_id = %s
                FOR UPDATE OF j
                """,
                (job_id,)
            )

            job = cur.fetchone()

            if job is None:
                raise HTTPException(
                    status_code=404,
                    detail="Inference job not found"
                )

            (
                current_status,
                organization_id,
                model_version_id,
                chunk_start_at,
                chunk_end_at,
                camera_id,
                facility_id
            ) = job

            # Prevent processing a completed job again
            if current_status != "queued":
                raise HTTPException(
                    status_code=409,
                    detail="Inference job already processed"
                )

            # Save detections only for successful jobs
            if result.status == "success":

                for material in result.materials:

                    cur.execute(
                        """
                        INSERT INTO material_metrics (
                            job_id,
                            organization_id,
                            facility_id,
                            camera_id,
                            model_version_id,
                            material_category_id,
                            chunk_start_at,
                            chunk_end_at,
                            item_count,
                            estimated_mass_kg,
                            avg_confidence,
                            min_confidence
                        )
                        SELECT
                            %s, %s, %s, %s, %s,
                            mc.material_category_id,
                            %s, %s, %s,
                            ROUND(
                                %s::numeric *
                                mc.default_unit_weight_grams
                                / 1000,
                                3
                            ),
                            %s, %s
                        FROM material_categories mc
                        WHERE mc.material_name = %s
                          AND mc.is_active = TRUE
                        RETURNING metric_id
                        """,
                        (
                            job_id,
                            organization_id,
                            facility_id,
                            camera_id,
                            model_version_id,
                            chunk_start_at,
                            chunk_end_at,
                            material.item_count,
                            material.item_count,
                            material.avg_confidence,
                            material.min_confidence,
                            material.material_name
                        )
                    )

                    if cur.fetchone() is None:
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                "Unknown or inactive material: "
                                + material.material_name
                            )
                        )

                    inserted_metrics += 1

            # Update the job outcome
            cur.execute(
                """
                UPDATE inference_jobs
                SET status = %s,
                    inference_duration_ms = %s,
                    error_message = %s
                WHERE job_id = %s
                """,
                (
                    result.status,
                    result.inference_duration_ms,
                    result.error_message,
                    job_id
                )
            )

    # Reaching here means the transaction committed
    return {
        "job_id": str(job_id),
        "status": result.status,
        "metrics_inserted": inserted_metrics
    }
