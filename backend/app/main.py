from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlalchemy.orm import Session
from backend.app.config import load_env
from backend.app.database import SessionLocal, engine
from backend.app import models
from backend.app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_HOURS,
    create_user_session,
    ensure_auth_schema,
    get_current_session_and_user,
    get_current_user,
    get_db,
    hash_password,
    verify_password,
)
from pydantic import BaseModel, Field
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile, BadZipFile
from fastapi import UploadFile, File
from backend.app.runner import (
    BenchmarkSession,
    MAX_UPLOAD_SIZE,
    detect_project_type_from_names,
    validate_zip_archive,
)
import math
import os
import re
import statistics
import threading

load_env()


UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploads" / "versions"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Limits simultaneous benchmark jobs within this API process.
# For multiple API worker processes, use a shared job queue/lock instead.
MAX_CONCURRENT_BENCHMARK_RUNS = 2
_benchmark_slots = threading.BoundedSemaphore(MAX_CONCURRENT_BENCHMARK_RUNS)

ensure_auth_schema(engine)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=80)
    email: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=6, max_length=72)
    full_name: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=1, max_length=72)


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None


class VersionCreate(BaseModel):
    version_name: str


class BenchmarkRunCreate(BaseModel):
    project_id: int
    baseline_version_id: int
    candidate_version_id: int
    iterations: int = Field(default=10, ge=1, le=100)
    regression_threshold: float = Field(default=10.0, ge=0, le=100)


CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"

app = FastAPI(title="perfTrack API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _user_payload(user: models.User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "created_at": user.created_at,
    }


def _set_session_cookie(response: Response, token: str):
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_HOURS * 3600,
    )


def _get_owned_project(db: Session, project_id: int, user_id: int) -> models.Project:
    project = db.query(models.Project).filter(
        models.Project.id == project_id,
        models.Project.owner_id == user_id,
    ).first()
    if not project:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )
    return project


@app.get("/")
def home():
    return {"message": "Welcome to perfTrack!"}


@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "service": "perfTrack API",
    }


@app.post("/api/auth/register")
def register_developer(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    username = payload.username.strip()
    email = payload.email.strip().lower()
    full_name = payload.full_name.strip() if payload.full_name else None

    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username):
        raise HTTPException(
            status_code=400,
            detail="Username must be 3-80 characters using letters, numbers, '.', '_' or '-'",
        )
    if "@" not in email or "." not in email.split("@", 1)[-1]:
        raise HTTPException(
            status_code=400,
            detail="Enter a valid email address",
        )

    existing_username = db.query(models.User).filter(
        func.lower(models.User.username) == username.lower()
    ).first()
    if existing_username:
        raise HTTPException(status_code=409, detail="Username is already taken")

    existing_email = db.query(models.User).filter(
        func.lower(models.User.email) == email
    ).first()
    if existing_email:
        raise HTTPException(status_code=409, detail="Email is already registered")

    try:
        pw_hash = hash_password(payload.password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))

    new_user = models.User(
        username=username,
        email=email,
        full_name=full_name,
        password_hash=pw_hash,
        is_active=1,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    token, session_row = create_user_session(db, new_user)
    _set_session_cookie(response, token)

    return {
        "message": "Developer account created",
        "access_token": token,
        "token_type": "bearer",
        "expires_at": session_row.expires_at,
        "user": _user_payload(new_user),
    }


@app.post("/api/auth/login")
def login_developer(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    identifier = payload.identifier.strip()
    lowered = identifier.lower()

    user = db.query(models.User).filter(
        (func.lower(models.User.username) == lowered)
        | (func.lower(models.User.email) == lowered)
    ).first()

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail="Invalid username/email or password",
        )

    if user.is_active != 1:
        raise HTTPException(status_code=403, detail="Account is disabled")

    token, session_row = create_user_session(db, user)
    _set_session_cookie(response, token)

    return {
        "message": "Signed in successfully",
        "access_token": token,
        "token_type": "bearer",
        "expires_at": session_row.expires_at,
        "user": _user_payload(user),
    }


@app.get("/api/auth/me")
def get_me(
    session_pair: tuple[models.User, models.UserSession] = Depends(
        get_current_session_and_user
    ),
):
    user, session_row = session_pair
    return {
        "user": _user_payload(user),
        "session": {
            "session_id": session_row.session_id,
            "expires_at": session_row.expires_at,
        },
    }


@app.post("/api/auth/logout")
def logout_developer(
    response: Response,
    session_pair: tuple[models.User, models.UserSession] = Depends(
        get_current_session_and_user
    ),
    db: Session = Depends(get_db),
):
    _, session_row = session_pair
    session_row.revoked = 1
    db.commit()
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"message": "Signed out successfully"}


@app.get("/api/projects")
def get_projects(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    projects = db.query(models.Project).filter(
        models.Project.owner_id == current_user.id
    ).order_by(models.Project.created_at.desc()).all()

    project_ids = [p.id for p in projects]
    run_counts = {}
    if project_ids:
        rows = db.query(
            models.BenchmarkRun.project_id,
            func.count(models.BenchmarkRun.id),
        ).filter(
            models.BenchmarkRun.project_id.in_(project_ids)
        ).group_by(models.BenchmarkRun.project_id).all()
        run_counts = {pid: count for pid, count in rows}

    return {
        "projects": [
            {
                "id": project.id,
                "name": project.name,
                "description": project.description,
                "status": project.status,
                "runs": run_counts.get(project.id, 0),
            }
            for project in projects
        ]
    }


@app.post("/api/projects")
def create_project(
    project_data: ProjectCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    new_project = models.Project(
        owner_id=current_user.id,
        name=project_data.name,
        description=project_data.description,
        status="Ready",
    )

    db.add(new_project)
    db.commit()
    db.refresh(new_project)

    return {
        "message": "Project created successfully",
        "project": {
            "id": new_project.id,
            "name": new_project.name,
            "description": new_project.description,
            "status": new_project.status,
            "runs": 0,
        },
    }


@app.post("/api/projects/{project_id}/versions")
def create_version(
    project_id: int,
    version_data: VersionCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _get_owned_project(db, project_id, current_user.id)

    new_version = models.ProjectVersion(
        project_id=project_id,
        version_name=version_data.version_name,
    )

    db.add(new_version)
    db.commit()
    db.refresh(new_version)

    return {
        "message": "Version created successfully",
        "version": {
            "id": new_version.id,
            "project_id": new_version.project_id,
            "version_name": new_version.version_name,
        },
    }


@app.get("/api/projects/{project_id}/versions")
def get_versions(
    project_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _get_owned_project(db, project_id, current_user.id)

    versions = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.project_id == project_id
    ).all()

    return {
        "versions": [
            {
                "id": version.id,
                "project_id": version.project_id,
                "version_name": version.version_name,
                "created_at": version.created_at,
            }
            for version in versions
        ]
    }


@app.post("/api/versions/{version_id}/upload")
def upload_version_archive(
    version_id: int,
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Find the requested version only if its parent project belongs to current_user
    version = db.query(models.ProjectVersion).join(
        models.Project,
        models.Project.id == models.ProjectVersion.project_id,
    ).filter(
        models.ProjectVersion.id == version_id,
        models.Project.owner_id == current_user.id,
    ).first()

    if not version:
        raise HTTPException(
            status_code=404,
            detail="Version not found",
        )

    # Check the file extension
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Only ZIP files are allowed",
        )

    # Check file size
    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)

    if file_size == 0 or file_size > MAX_UPLOAD_SIZE:
        max_mb = MAX_UPLOAD_SIZE // (1024 * 1024)
        raise HTTPException(
            status_code=400,
            detail=f"ZIP file must be between 1 byte and {max_mb} MB",
        )

    # Validate ZIP structure and contents
    try:
        with ZipFile(file.file) as archive:
            project_files = validate_zip_archive(archive)
            project_type = detect_project_type_from_names(project_files)
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )
    except BadZipFile:
        raise HTTPException(
            status_code=400,
            detail="Invalid ZIP archive",
        )

    # Save using a generated filename, not the uploaded filename
    previous_archive = Path(version.archive_path) if version.archive_path else None
    saved_filename = f"{uuid4().hex}.zip"
    saved_path = UPLOAD_DIR / saved_filename

    file.file.seek(0)

    try:
        with saved_path.open("wb") as destination:
            while chunk := file.file.read(1024 * 1024):
                destination.write(chunk)

        version.archive_path = str(saved_path)
        db.commit()
        if previous_archive and previous_archive != saved_path:
            previous_archive.unlink(missing_ok=True)

    except Exception:
        db.rollback()
        saved_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500,
            detail="Could not save uploaded archive",
        )

    finally:
        file.file.close()

    return {
        "message": "ZIP archive uploaded successfully",
        "version_id": version.id,
        "filename": saved_filename,
        "project_type": project_type,
    }


def _valid_non_negative_number(value):
    """Return a finite, non-negative float, or None for invalid measurements."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(number) or number < 0:
        return None

    return number


def _execute_benchmark_run(run_id: int):
    db = SessionLocal()

    try:
        benchmark_run = db.query(models.BenchmarkRun).filter(
            models.BenchmarkRun.id == run_id
        ).first()

        if not benchmark_run:
            print(f"Benchmark run {run_id} was not found")
            return

        benchmark_run.status = "Running"
        db.commit()

        baseline = db.query(models.ProjectVersion).filter(
            models.ProjectVersion.id == benchmark_run.baseline_version_id
        ).first()

        candidate = db.query(models.ProjectVersion).filter(
            models.ProjectVersion.id == benchmark_run.candidate_version_id
        ).first()

        if not baseline or not candidate:
            raise ValueError("Baseline or candidate version was not found")

        for version in [baseline, candidate]:
            if not version.archive_path or not Path(version.archive_path).is_file():
                raise FileNotFoundError(
                    f"Uploaded archive not found for version {version.version_name}"
                )

            with BenchmarkSession(version.archive_path) as session:
                try:
                    prep = session.prepare()
                except Exception as prep_error:
                    prep = {"success": False, "error": str(prep_error)}

                if not isinstance(prep, dict) or not prep.get("success"):
                    prep_err = (
                        prep.get("error") if isinstance(prep, dict) else "Benchmark setup failed"
                    )
                    db.add(models.BenchmarkResult(
                        benchmark_run_id=run_id,
                        version_id=version.id,
                        iteration_number=1,
                        execution_time_seconds=None,
                        cpu_percent=None,
                        memory_mb=None,
                        success=0,
                        error_message=str(prep_err) if prep_err else "Benchmark setup failed",
                    ))
                    db.commit()
                    raise RuntimeError(
                        f"Benchmark setup failed for version {version.version_name}: "
                        f"{prep_err or 'Unknown error'}"
                    )

                for iteration in range(1, benchmark_run.iterations + 1):
                    # Convert runner exceptions into a persisted failed iteration.
                    try:
                        result = session.run_iteration()
                        if not isinstance(result, dict):
                            raise TypeError("Benchmark runner returned an invalid result")
                    except Exception as runner_error:
                        result = {
                            "success": False,
                            "error": str(runner_error),
                        }

                    execution_time = _valid_non_negative_number(
                        result.get("execution_time_seconds")
                    )
                    cpu_percent = _valid_non_negative_number(
                        result.get("cpu_percent")
                    )
                    memory_mb = _valid_non_negative_number(
                        result.get("memory_mb")
                    )

                    iteration_success = bool(result.get("success"))
                    error_message = result.get("error")

                    # A successful runner response must include a usable duration.
                    if iteration_success and execution_time is None:
                        iteration_success = False
                        error_message = (
                            "Benchmark returned an invalid or missing execution time"
                        )

                    db.add(models.BenchmarkResult(
                        benchmark_run_id=run_id,
                        version_id=version.id,
                        iteration_number=iteration,
                        execution_time_seconds=execution_time,
                        cpu_percent=cpu_percent,
                        memory_mb=memory_mb,
                        success=1 if iteration_success else 0,
                        error_message=str(error_message) if error_message else None,
                    ))
                    db.commit()

                    # Preserve the failed iteration in the database, then fail the run.
                    if not iteration_success:
                        raise RuntimeError(
                            f"Benchmark failed for version {version.version_name}, "
                            f"iteration {iteration}: {error_message or 'Unknown error'}"
                        )

        # Only successful iterations with valid execution times are compared.
        baseline_results = db.query(models.BenchmarkResult).filter(
            models.BenchmarkResult.benchmark_run_id == run_id,
            models.BenchmarkResult.version_id == baseline.id,
            models.BenchmarkResult.success == 1,
            models.BenchmarkResult.execution_time_seconds.isnot(None),
        ).all()

        candidate_results = db.query(models.BenchmarkResult).filter(
            models.BenchmarkResult.benchmark_run_id == run_id,
            models.BenchmarkResult.version_id == candidate.id,
            models.BenchmarkResult.success == 1,
            models.BenchmarkResult.execution_time_seconds.isnot(None),
        ).all()

        if (
            len(baseline_results) != benchmark_run.iterations
            or len(candidate_results) != benchmark_run.iterations
        ):
            raise ValueError(
                "Every baseline and candidate iteration must succeed before comparison"
            )

        baseline_median = statistics.median(
            r.execution_time_seconds for r in baseline_results
        )
        candidate_median = statistics.median(
            r.execution_time_seconds for r in candidate_results
        )

        if not math.isfinite(baseline_median) or baseline_median <= 0:
            raise ValueError(
                "Baseline execution time must be greater than zero "
                "to calculate regression percentage."
            )

        if not math.isfinite(candidate_median) or candidate_median < 0:
            raise ValueError("Candidate median execution time is invalid")

        regression_percent = (
            (candidate_median - baseline_median) / baseline_median
        ) * 100

        if not math.isfinite(regression_percent):
            raise ValueError("Regression calculation produced an invalid value")

        benchmark_run.baseline_median_seconds = baseline_median
        benchmark_run.candidate_median_seconds = candidate_median
        benchmark_run.regression_percent = regression_percent
        benchmark_run.status = (
            "Regression Detected"
            if regression_percent > benchmark_run.regression_threshold
            else "Completed"
        )

        db.commit()

        print(f"Baseline median: {baseline_median}")
        print(f"Candidate median: {candidate_median}")
        print(f"Regression: {regression_percent:.2f}%")

    except Exception as error:
        db.rollback()

        try:
            failed_run = db.query(models.BenchmarkRun).filter(
                models.BenchmarkRun.id == run_id
            ).first()

            if failed_run:
                failed_run.status = "Failed"
                db.commit()
        except Exception as status_error:
            db.rollback()
            print(f"Could not mark benchmark run {run_id} as Failed: {status_error}")

        print(f"Benchmark execution error for run {run_id}: {error}")

    finally:
        db.close()


def execute_benchmark_run(run_id: int):
    # BackgroundTasks can start multiple jobs in this process. A semaphore
    # bounds concurrent Docker workloads and queues excess jobs until a slot
    # becomes available. This is process-local, not a distributed job queue.
    with _benchmark_slots:
        _execute_benchmark_run(run_id)


@app.post("/api/benchmark-runs")
def create_benchmark_run(
    run_data: BenchmarkRunCreate,
    background_tasks: BackgroundTasks,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if run_data.baseline_version_id == run_data.candidate_version_id:
        raise HTTPException(
            status_code=400,
            detail="Baseline and candidate versions must be different",
        )

    _get_owned_project(db, run_data.project_id, current_user.id)

    baseline = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.id == run_data.baseline_version_id,
        models.ProjectVersion.project_id == run_data.project_id,
    ).first()

    candidate = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.id == run_data.candidate_version_id,
        models.ProjectVersion.project_id == run_data.project_id,
    ).first()

    if not baseline or not candidate:
        raise HTTPException(
            status_code=400,
            detail="Both versions must belong to the selected project",
        )

    if not baseline.archive_path or not candidate.archive_path:
        raise HTTPException(
            status_code=400,
            detail="Both versions must have uploaded ZIP archives",
        )

    if not Path(baseline.archive_path).is_file() or not Path(candidate.archive_path).is_file():
        raise HTTPException(
            status_code=400,
            detail="One or both uploaded ZIP archives could not be found on the server",
        )

    new_run = models.BenchmarkRun(
        project_id=run_data.project_id,
        baseline_version_id=run_data.baseline_version_id,
        candidate_version_id=run_data.candidate_version_id,
        iterations=run_data.iterations,
        regression_threshold=run_data.regression_threshold,
        status="Pending",
    )

    db.add(new_run)
    db.commit()
    db.refresh(new_run)

    background_tasks.add_task(
        execute_benchmark_run,
        new_run.id,
    )

    return {
        "message": "Benchmark configuration saved",
        "benchmark_run": {
            "id": new_run.id,
            "project_id": new_run.project_id,
            "baseline_version_id": new_run.baseline_version_id,
            "candidate_version_id": new_run.candidate_version_id,
            "iterations": new_run.iterations,
            "regression_threshold": new_run.regression_threshold,
            "status": new_run.status,
        },
    }


@app.get("/api/benchmark-runs")
def get_benchmark_runs(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owned_projects = db.query(models.Project).filter(
        models.Project.owner_id == current_user.id
    ).all()
    projects_by_id = {p.id: p.name for p in owned_projects}
    owned_project_ids = list(projects_by_id.keys())

    if not owned_project_ids:
        return {"runs": []}

    runs = db.query(models.BenchmarkRun).filter(
        models.BenchmarkRun.project_id.in_(owned_project_ids)
    ).order_by(
        models.BenchmarkRun.created_at.desc()
    ).all()

    versions_by_id = {
        v.id: v.version_name
        for v in db.query(models.ProjectVersion).filter(
            models.ProjectVersion.project_id.in_(owned_project_ids)
        ).all()
    }

    return {
        "runs": [
            {
                "id": run.id,
                "project_id": run.project_id,
                "project_name": projects_by_id.get(run.project_id, f"Project #{run.project_id}"),
                "baseline_version_id": run.baseline_version_id,
                "baseline_version_name": versions_by_id.get(run.baseline_version_id, f"Version #{run.baseline_version_id}"),
                "candidate_version_id": run.candidate_version_id,
                "candidate_version_name": versions_by_id.get(run.candidate_version_id, f"Version #{run.candidate_version_id}"),
                "iterations": run.iterations,
                "regression_threshold": run.regression_threshold,
                "status": run.status,
                "created_at": run.created_at,
                "baseline_median_seconds": run.baseline_median_seconds,
                "candidate_median_seconds": run.candidate_median_seconds,
                "regression_percent": run.regression_percent,
            }
            for run in runs
        ]
    }


def _summarize_version_metrics(version_results, fallback_median):
    """Aggregate execution time, CPU, and RAM analytics for one version in a run."""
    successful = [r for r in version_results if r.success == 1]
    failed_count = sum(1 for r in version_results if r.success != 1)
    times = [r.execution_time_seconds for r in successful if r.execution_time_seconds is not None]
    cpus = [r.cpu_percent for r in successful if r.cpu_percent is not None]
    mems = [r.memory_mb for r in successful if r.memory_mb is not None]

    median_time = fallback_median
    if median_time is None and times:
        median_time = statistics.median(times)

    return {
        "successful_iterations": len(successful),
        "failed_iterations": failed_count,
        "median_time_seconds": median_time,
        "avg_time_seconds": (sum(times) / len(times)) if times else None,
        "min_time_seconds": min(times) if times else None,
        "max_time_seconds": max(times) if times else None,
        "avg_cpu_percent": (sum(cpus) / len(cpus)) if cpus else None,
        "peak_cpu_percent": max(cpus) if cpus else None,
        "avg_memory_mb": (sum(mems) / len(mems)) if mems else None,
        "peak_memory_mb": max(mems) if mems else None,
    }


@app.get("/api/benchmark-runs/{run_id}/results")
def get_benchmark_run_results(
    run_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    benchmark_run = db.query(models.BenchmarkRun).join(
        models.Project,
        models.Project.id == models.BenchmarkRun.project_id,
    ).filter(
        models.BenchmarkRun.id == run_id,
        models.Project.owner_id == current_user.id,
    ).first()

    if not benchmark_run:
        raise HTTPException(
            status_code=404,
            detail="Benchmark run not found"
        )

    project = db.query(models.Project).filter(
        models.Project.id == benchmark_run.project_id
    ).first()
    baseline_version = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.id == benchmark_run.baseline_version_id
    ).first()
    candidate_version = db.query(models.ProjectVersion).filter(
        models.ProjectVersion.id == benchmark_run.candidate_version_id
    ).first()

    results = db.query(models.BenchmarkResult).filter(
        models.BenchmarkResult.benchmark_run_id == run_id
    ).order_by(
        models.BenchmarkResult.version_id,
        models.BenchmarkResult.iteration_number
    ).all()

    baseline_rows = [r for r in results if r.version_id == benchmark_run.baseline_version_id]
    candidate_rows = [r for r in results if r.version_id == benchmark_run.candidate_version_id]
    baseline_summary = _summarize_version_metrics(
        baseline_rows, benchmark_run.baseline_median_seconds
    )
    candidate_summary = _summarize_version_metrics(
        candidate_rows, benchmark_run.candidate_median_seconds
    )

    def _diff(cand, base):
        if cand is None or base is None:
            return None
        return cand - base

    return {
        "run_id": run_id,
        "project_id": benchmark_run.project_id,
        "project_name": project.name if project else f"Project #{benchmark_run.project_id}",
        "baseline_version_id": benchmark_run.baseline_version_id,
        "baseline_version_name": (
            baseline_version.version_name
            if baseline_version
            else f"Version #{benchmark_run.baseline_version_id}"
        ),
        "candidate_version_id": benchmark_run.candidate_version_id,
        "candidate_version_name": (
            candidate_version.version_name
            if candidate_version
            else f"Version #{benchmark_run.candidate_version_id}"
        ),
        "iterations": benchmark_run.iterations,
        "created_at": benchmark_run.created_at,
        "status": benchmark_run.status,
        "baseline_median_seconds": benchmark_run.baseline_median_seconds,
        "candidate_median_seconds": benchmark_run.candidate_median_seconds,
        "regression_percent": benchmark_run.regression_percent,
        "regression_threshold": benchmark_run.regression_threshold,
        "analytics": {
            "baseline": baseline_summary,
            "candidate": candidate_summary,
            "delta": {
                "execution_time_seconds": _diff(
                    candidate_summary["median_time_seconds"],
                    baseline_summary["median_time_seconds"],
                ),
                "execution_time_percent": benchmark_run.regression_percent,
                "cpu_percent_diff": _diff(
                    candidate_summary["avg_cpu_percent"],
                    baseline_summary["avg_cpu_percent"],
                ),
                "memory_mb_diff": _diff(
                    candidate_summary["avg_memory_mb"],
                    baseline_summary["avg_memory_mb"],
                ),
            },
        },
        "total_results": len(results),
        "results": [
            {
                "id": result.id,
                "version_id": result.version_id,
                "iteration_number": result.iteration_number,
                "execution_time_seconds": result.execution_time_seconds,
                "cpu_percent": result.cpu_percent,
                "memory_mb": result.memory_mb,
                "success": bool(result.success),
                "error_message": result.error_message
            }
            for result in results
        ]
    }


@app.get("/api/analytics")
def get_analytics(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    runs = db.query(models.BenchmarkRun).join(
        models.Project,
        models.Project.id == models.BenchmarkRun.project_id,
    ).filter(
        models.Project.owner_id == current_user.id,
        models.BenchmarkRun.status.in_([
            "Completed",
            "Regression Detected"
        ])
    ).order_by(
        models.BenchmarkRun.created_at.asc()
    ).all()

    analytics = []

    for run in runs:
        results = db.query(models.BenchmarkResult).filter(
            models.BenchmarkResult.benchmark_run_id == run.id,
            models.BenchmarkResult.version_id == run.candidate_version_id,
            models.BenchmarkResult.success == 1
        ).all()

        if not results:
            continue

        version = db.query(models.ProjectVersion).filter(
            models.ProjectVersion.id == run.candidate_version_id
        ).first()

        def average(values):
            valid_values = [v for v in values if v is not None]
            if not valid_values:
                return None
            return sum(valid_values) / len(valid_values)

        analytics.append({
            "run_id": run.id,
            "project_id": run.project_id,
            "version": version.version_name if version else "Unknown",
            "created_at": run.created_at,
            "executionTime": average([
                r.execution_time_seconds for r in results
            ]),
            "cpu": average([
                r.cpu_percent for r in results
            ]),
            "ram": average([
                r.memory_mb for r in results
            ])
        })

    return {"analytics": analytics}
