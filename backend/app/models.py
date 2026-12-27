
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Float
from sqlalchemy.sql import func

from backend.app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    username = Column(String(80), unique=True, index=True, nullable=False)

    email = Column(String(150), unique=True, index=True, nullable=False)

    full_name = Column(String(120), nullable=True)

    password_hash = Column(String(255), nullable=False)

    is_active = Column(Integer, nullable=False, default=1)

    created_at = Column(DateTime, server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    session_id = Column(String(64), unique=True, index=True, nullable=False)

    user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    expires_at = Column(DateTime, nullable=False)

    revoked = Column(Integer, nullable=False, default=0)

    created_at = Column(DateTime, server_default=func.now())


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    owner_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        index=True,
    )

    name = Column(String(150), nullable=False)

    description = Column(Text, nullable=True)

    status = Column(String(30), nullable=False, default="Ready")

    created_at = Column(DateTime, server_default=func.now())


class ProjectVersion(Base):
    __tablename__ = "project_versions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    project_id = Column(
        Integer,
        ForeignKey("projects.id"),
        nullable=False
    )

    version_name = Column(String(100), nullable=False)

    archive_path = Column(String(500), nullable=True)

    created_at = Column(DateTime, server_default=func.now())


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    project_id = Column(
        Integer,
        ForeignKey("projects.id"),
        nullable=False
    )

    baseline_version_id = Column(
        Integer,
        ForeignKey("project_versions.id"),
        nullable=False
    )

    candidate_version_id = Column(
        Integer,
        ForeignKey("project_versions.id"),
        nullable=False
    )

    iterations = Column(Integer, nullable=False, default=10)

    regression_threshold = Column(Float, nullable=False, default=10.0)
    
    baseline_median_seconds = Column(Float, nullable=True)
    candidate_median_seconds = Column(Float, nullable=True)
    regression_percent = Column(Float, nullable=True)

    status = Column(String(30), nullable=False, default="Pending")

    created_at = Column(DateTime, server_default=func.now())


class BenchmarkResult(Base):
    __tablename__ = "benchmark_results"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    benchmark_run_id = Column(
        Integer,
        ForeignKey("benchmark_runs.id"),
        nullable=False
    )

    version_id = Column(
        Integer,
        ForeignKey("project_versions.id"),
        nullable=False
    )

    iteration_number = Column(Integer, nullable=False)

    execution_time_seconds = Column(Float, nullable=True)

    cpu_percent = Column(Float, nullable=True)

    memory_mb = Column(Float, nullable=True)

    success = Column(Integer, nullable=False, default=1)

    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, server_default=func.now())

