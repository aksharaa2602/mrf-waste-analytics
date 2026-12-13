# MRF Waste Analytics Backend

## Overview

A backend API for a Material Recovery Facility (MRF) Waste Analytics platform, developed using FastAPI and PostgreSQL.

The application provides secure organization-based facility access, waste material analytics, camera monitoring, and GPU inference result ingestion.

## Technology Stack

- Python
- FastAPI
- PostgreSQL 19
- Psycopg 3
- bcrypt
- PyJWT
- Pydantic

## Features

### 1. Authentication and Authorization

- Login with email and password
- bcrypt password verification
- JWT access tokens
- Organization-based access control
- Protection against cross-organization facility access

### 2. Facility Analytics

- Facility KPI overview
- Material mix breakdown
- Hourly and daily throughput trends in IST
- Camera and inference pipeline health

### 3. GPU Inference Ingestion

- Internal API-key authentication
- Inference job status updates
- Material detection validation
- Estimated weight calculation
- PostgreSQL transactions
- Duplicate-processing protection
- Failed-job handling and transaction rollback

## Database

The backend uses the provided PostgreSQL schema without changing its table definitions.

Tables:

- organizations
- users
- facilities
- cameras
- material_categories
- model_versions
- inference_jobs
- material_metrics

## Setup Instructions

### 1. Create a virtual environment

```powershell
python -m venv .venv
```

Activate the environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

### 3. Configure PostgreSQL

Create the database `mrf_waste_analytics` and import the original `schema.sql`.

Ensure PostgreSQL's client library (`libpq`) is available to Psycopg.

### 4. Configure environment variables

Copy `.env.example` to `.env` and supply the database credentials, JWT secret and GPU service API key.

Never commit real credentials or secrets.

### 5. Start the backend

```powershell
python -m uvicorn main:app --reload
```

Open the API documentation:

http://127.0.0.1:8000/docs

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| POST | `/auth/login` | User authentication |
| GET | `/facilities` | List authorized facilities |
| GET | `/facilities/{facility_id}` | Retrieve facility details |
| GET | `/facilities/{facility_id}/overview` | Facility KPIs |
| GET | `/facilities/{facility_id}/material-mix` | Material breakdown |
| GET | `/facilities/{facility_id}/throughput` | Hourly and daily throughput |
| GET | `/facilities/{facility_id}/health` | Camera and pipeline health |
| POST | `/internal/inference-results/{job_id}` | GPU inference ingestion |

## Security

Protected facility endpoints validate JWT access tokens and restrict database queries to the authenticated user's organization.

The internal inference endpoint uses a separate service API key.

SQL queries use parameterized values to reduce SQL injection risks.

Database transactions prevent partial inference result writes.

## Analytics Calculations

**Estimated material mass (kg)**

`item_count × default_unit_weight_grams / 1000`

**Estimated recovery rate (%)**

`outfeed_mass_kg / infeed_mass_kg × 100`

Recovery rate is returned as null when infeed mass is zero.

Hourly and daily trend buckets use the Asia/Kolkata timezone.

## Testing

The backend was manually tested for:

- Successful and unsuccessful login
- JWT authorization
- Multi-tenant isolation
- Facility KPI calculations
- Material percentages and confidence
- Hourly and daily throughput
- Camera heartbeat monitoring
- Failed inference reporting
- GPU API-key authentication
- Duplicate inference handling
- Transaction rollback

## Notes

The project uses simulated data for testing and does not require a connected physical GPU.

The original database schema is preserved.

Additional hardening and automated tests would be required before production deployment.