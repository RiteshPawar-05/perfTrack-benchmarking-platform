import "./App.css";
import { useEffect, useState } from "react";
import {
  getApiStatus,
  getProjects,
  createProject,
  getVersions,
  createVersion,
  uploadVersionArchive,
  createBenchmarkRun,
  getBenchmarkRuns,
  getBenchmarkRunResults,
  getAnalytics,
  registerDeveloper,
  loginDeveloper,
  getCurrentSessionUser,
  logoutDeveloper,
  getStoredToken,
  setUnauthorizedHandler,
} from "./api";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

import { jsPDF } from "jspdf";
import autoTable from "jspdf-autotable";

function App() {
  const [currentUser, setCurrentUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(() => Boolean(getStoredToken()));
  const [authMode, setAuthMode] = useState("login");
  const [authIdentifier, setAuthIdentifier] = useState("");
  const [authUsername, setAuthUsername] = useState("");
  const [authEmail, setAuthEmail] = useState("");
  const [authFullName, setAuthFullName] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [authError, setAuthError] = useState("");
  const [apiMessage, setApiMessage] = useState("Connecting to backend...");
  const [projectList, setProjectList] = useState([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [projectsError, setProjectsError] = useState("");
  const [projectName, setProjectName] = useState("");
  const [projectDescription, setProjectDescription] = useState("");
  const [creatingProject, setCreatingProject] = useState(false);
  const [createError, setCreateError] = useState("");
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [versions, setVersions] = useState([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionError, setVersionError] = useState("");
  const [creatingVersion, setCreatingVersion] = useState(false);
  const [versionName, setVersionName] = useState("");
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [zipFile, setZipFile] = useState(null);
  const [uploadingZip, setUploadingZip] = useState(false);
  const [uploadMessage, setUploadMessage] = useState("");
  const [uploadError, setUploadError] = useState("");
  // Benchmark configuration
  const [baselineVersionId, setBaselineVersionId] = useState("");
  const [iterations, setIterations] = useState(10);
  const [regressionThreshold, setRegressionThreshold] = useState(10);
  const [creatingBenchmark, setCreatingBenchmark] = useState(false);
  const [benchmarkMessage, setBenchmarkMessage] = useState("");
  const [benchmarkError, setBenchmarkError] = useState("");
  const [candidateVersionId, setCandidateVersionId] = useState("");
  const [benchmarkRuns, setBenchmarkRuns] = useState([]);
  const [runsLoading, setRunsLoading] = useState(true);
  const [runsError, setRunsError] = useState("");
  const [selectedRun, setSelectedRun] = useState(null);
  const [selectedRunResults, setSelectedRunResults] = useState(null);
  const [resultsLoading, setResultsLoading] = useState(false);
  const [resultsError, setResultsError] = useState("");
  const [runSearch, setRunSearch] = useState("");
  const [analyticsData, setAnalyticsData] = useState([]);
  const [statusFilter, setStatusFilter] = useState("All");
  const [activeSection, setActiveSection] = useState("dashboard");
  const [selectedReportRunId, setSelectedReportRunId] = useState("");
  const [exportingReport, setExportingReport] = useState(false);
  const [reportError, setReportError] = useState("");

  function resetWorkspaceState() {
    setProjectList([]);
    setProjectsLoading(false);
    setProjectsError("");
    setSelectedProjectId("");
    setVersions([]);
    setVersionsLoading(false);
    setVersionError("");
    setSelectedVersionId("");
    setZipFile(null);
    setUploadMessage("");
    setUploadError("");
    setBaselineVersionId("");
    setCandidateVersionId("");
    setBenchmarkMessage("");
    setBenchmarkError("");
    setBenchmarkRuns([]);
    setRunsLoading(false);
    setRunsError("");
    setSelectedRun(null);
    setSelectedRunResults(null);
    setResultsError("");
    setAnalyticsData([]);
    setSelectedReportRunId("");
    setReportError("");
  }

  // Keep the sidebar highlight in sync with the section visible on screen.
  useEffect(() => {
    if (!currentUser) return;

    const sectionIds = ["dashboard", "projects", "benchmarks", "analytics", "reports"];
    const sections = sectionIds
      .map((id) => document.getElementById(id))
      .filter(Boolean);

    if (!sections.length) return;

    const observer = new IntersectionObserver(
      (entries) => {
        const visibleSections = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);

        if (visibleSections.length > 0) {
          setActiveSection(visibleSections[0].target.id);
        }
      },
      {
        root: null,
        rootMargin: "-15% 0px -65% 0px",
        threshold: [0, 0.1, 0.25, 0.5],
      },
    );

    sections.forEach((section) => observer.observe(section));
    return () => observer.disconnect();
  }, [currentUser]);

  function navigateToSection(event, sectionId) {
    event.preventDefault();
    const section = document.getElementById(sectionId);
    if (!section) return;

    setActiveSection(sectionId);
    section.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCurrentUser(null);
      resetWorkspaceState();
    });

    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    getApiStatus()
      .then((data) => setApiMessage(data.status))
      .catch(() => setApiMessage("Backend connection failed..."));
  }, []);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      return;
    }

    let isCancelled = false;
    getCurrentSessionUser()
      .then((data) => {
        if (!isCancelled) {
          setCurrentUser(data.user);
        }
      })
      .catch(() => {
        if (!isCancelled) {
          setCurrentUser(null);
        }
      })
      .finally(() => {
        if (!isCancelled) {
          setAuthChecking(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!currentUser) {
      return;
    }

    let isCancelled = false;
    getProjects()
      .then((data) => {
        if (!isCancelled) {
          setProjectList(data);
          setSelectedProjectId((prev) =>
            prev && data.some((p) => String(p.id) === prev)
              ? prev
              : data.length > 0
                ? String(data[0].id)
                : "",
          );
          setProjectsError("");
        }
      })
      .catch(() => {
        if (!isCancelled) {
          setProjectsError(
            "Could not load projects. Check that the backend is running.",
          );
        }
      })
      .finally(() => {
        if (!isCancelled) {
          setProjectsLoading(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [currentUser]);

  useEffect(() => {
    if (!currentUser || !selectedProjectId) {
      return;
    }

    let isCancelled = false;
    getVersions(selectedProjectId)
      .then((data) => {
        if (!isCancelled) {
          setVersions(data);
          setVersionError("");
          setVersionsLoading(false);
        }
      })
      .catch((error) => {
        if (!isCancelled) {
          setVersionError(error.message);
          setVersionsLoading(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [currentUser, selectedProjectId]);

  useEffect(() => {
    if (!currentUser) return;

    let isMounted = true;
    let isFetching = false;

    async function loadBenchmarkRuns() {
      if (isFetching) return;

      isFetching = true;

      try {
        const data = await getBenchmarkRuns();

        if (isMounted) {
          setBenchmarkRuns(data);
          setRunsError("");
        }
      } catch (error) {
        if (isMounted) {
          setRunsError(error.message);
        }
      } finally {
        isFetching = false;

        if (isMounted) {
          setRunsLoading(false);
        }
      }
    }

    loadBenchmarkRuns();

    const intervalId = setInterval(loadBenchmarkRuns, 2000);

    return () => {
      isMounted = false;
      clearInterval(intervalId);
    };
  }, [currentUser]);

  const completedRunsSignature = benchmarkRuns
    .filter(
      (run) =>
        run.status === "Completed" || run.status === "Regression Detected",
    )
    .map((run) => `${run.id}:${run.status}`)
    .join("|");

  useEffect(() => {
    if (!currentUser) return;

    let isCancelled = false;

    getAnalytics()
      .then((data) => {
        if (!isCancelled) {
          setAnalyticsData(data);
        }
      })
      .catch((error) => {
        console.error("Failed to load analytics:", error);
      });

    return () => {
      isCancelled = true;
    };
  }, [currentUser, completedRunsSignature]);

  const activeSelectedRun = selectedRun
    ? benchmarkRuns.find((run) => run.id === selectedRun.id) || selectedRun
    : null;
  const activeSelectedRunId = activeSelectedRun?.id ?? null;
  const activeSelectedRunStatus = activeSelectedRun?.status ?? null;

  useEffect(() => {
    if (!activeSelectedRunId) return;

    let isCancelled = false;
    getBenchmarkRunResults(activeSelectedRunId)
      .then((result) => {
        if (!isCancelled) {
          setSelectedRunResults(result);
          setResultsError("");
        }
      })
      .catch((error) => {
        if (!isCancelled) {
          setResultsError(error.message || "Could not load benchmark results.");
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [activeSelectedRunId, activeSelectedRunStatus]);

  const effectiveReportRunId =
    selectedReportRunId &&
      benchmarkRuns.some((run) => String(run.id) === selectedReportRunId)
      ? selectedReportRunId
      : benchmarkRuns.length > 0
        ? String(benchmarkRuns[0].id)
        : "";

  async function handleCreateProject(event) {
    event.preventDefault();

    if (!projectName.trim()) {
      setCreateError("Please enter a project name.");
      return;
    }

    setCreatingProject(true);
    setCreateError("");

    try {
      await createProject({
        name: projectName.trim(),
        description: projectDescription.trim(),
      });

      const updatedProjects = await getProjects();
      setProjectList(updatedProjects);
      setSelectedProjectId((prev) =>
        prev || (updatedProjects.length > 0 ? String(updatedProjects[0].id) : ""),
      );

      setProjectName("");
      setProjectDescription("");
    } catch (error) {
      setCreateError(error.message || "Could not create project.");
    } finally {
      setCreatingProject(false);
    }
  }

  async function handleCreateVersion(event) {
    event.preventDefault();

    if (!versionName.trim() || !selectedProjectId) {
      setVersionError("Enter a version name and select a project.");
      return;
    }

    setCreatingVersion(true);
    setVersionError("");

    try {
      await createVersion(selectedProjectId, versionName.trim());

      const updatedVersions = await getVersions(selectedProjectId);
      setVersions(updatedVersions);
      setVersionName("");
    } catch (error) {
      setVersionError(error.message || "Could not create version.");
    } finally {
      setCreatingVersion(false);
    }
  }

  async function handleUploadVersion(event) {
    event.preventDefault();

    if (!selectedVersionId || !zipFile) {
      setUploadError("Select a version and a ZIP file.");
      return;
    }

    setUploadingZip(true);
    setUploadError("");
    setUploadMessage("");

    try {
      const result = await uploadVersionArchive(selectedVersionId, zipFile);

      setUploadMessage(
        result.project_type
          ? `${result.message} (Detected: ${result.project_type})`
          : result.message,
      );
      setZipFile(null);
      event.target.reset();
    } catch (error) {
      setUploadError(error.message || "ZIP upload failed.");
    } finally {
      setUploadingZip(false);
    }
  }

  async function handleCreateBenchmark(event) {
    event.preventDefault();

    if (!selectedProjectId || !baselineVersionId || !candidateVersionId) {
      setBenchmarkError("Select a project, baseline and candidate version.");
      return;
    }

    if (baselineVersionId === candidateVersionId) {
      setBenchmarkError("Baseline and candidate versions must be different.");
      return;
    }

    setCreatingBenchmark(true);
    setBenchmarkError("");
    setBenchmarkMessage("");

    try {
      const result = await createBenchmarkRun({
        project_id: Number(selectedProjectId),
        baseline_version_id: Number(baselineVersionId),
        candidate_version_id: Number(candidateVersionId),
        iterations: Number(iterations),
        regression_threshold: Number(regressionThreshold),
      });

      const updatedRuns = await getBenchmarkRuns();
      setBenchmarkRuns(updatedRuns);

      setBenchmarkMessage(
        `Benchmark configuration saved. Run ID: ${result.benchmark_run.id}`,
      );

      setBaselineVersionId("");
      setCandidateVersionId("");
    } catch (error) {
      setBenchmarkError(error.message);
    } finally {
      setCreatingBenchmark(false);
    }
  }

  const filteredRuns = benchmarkRuns.filter((run) => {
    const matchesStatus =
      statusFilter === "All" || run.status === statusFilter;

    const projectName =
      projectList.find((project) => project.id === run.project_id)?.name || "";

    const searchTerm = runSearch.trim().toLowerCase();
    const matchesSearch =
      !searchTerm ||
      String(run.id).includes(searchTerm) ||
      projectName.toLowerCase().includes(searchTerm);

    return matchesStatus && matchesSearch;
  });

  const completedRuns = benchmarkRuns.filter(
    (run) =>
      (run.status === "Completed" || run.status === "Regression Detected") &&
      run.regression_percent !== null &&
      run.regression_percent !== undefined &&
      Number.isFinite(Number(run.regression_percent)),
  );

  const averageImprovement =
    completedRuns.length > 0
      ? completedRuns.reduce(
        (total, run) => total - Number(run.regression_percent),
        0,
      ) / completedRuns.length
      : null;

  const regressionCount = benchmarkRuns.filter(
    (run) => run.status === "Regression Detected",
  ).length;

  const metrics = [
    {
      label: "Total Projects",
      value: projectList.length,
      detail: "Projects created",
    },
    {
      label: "Benchmark Runs",
      value: benchmarkRuns.length,
      detail: "Across all projects",
    },
    {
      label: "Avg. Improvement",
      value:
        averageImprovement === null
          ? "—"
          : `${averageImprovement > 0 ? "+" : ""}${averageImprovement.toFixed(2)}%`,
      detail: "Across completed comparisons",
      positive: averageImprovement !== null && averageImprovement >= 0,
    },
    {
      label: "Regressions",
      value: regressionCount,
      detail: "Need investigation",
      warning: regressionCount > 0,
    },
  ];

  function formatMetric(value, decimals = 3, suffix = "") {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
      return "N/A";
    }
    return `${Number(value).toFixed(decimals)}${suffix}`;
  }

  function formatSignedMetric(value, decimals = 3, suffix = "") {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
      return "N/A";
    }
    const num = Number(value);
    return `${num > 0 ? "+" : ""}${num.toFixed(decimals)}${suffix}`;
  }

  function summarizeRowsLocally(rows, fallbackMedian) {
    const successful = rows.filter((r) => r.success);
    const failed = rows.length - successful.length;
    const times = successful
      .map((r) => r.execution_time_seconds)
      .filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v)))
      .map(Number);
    const cpus = successful
      .map((r) => r.cpu_percent)
      .filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v)))
      .map(Number);
    const mems = successful
      .map((r) => r.memory_mb)
      .filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v)))
      .map(Number);

    const avg = (arr) =>
      arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null;
    const sorted = [...times].sort((a, b) => a - b);
    const computedMedian = sorted.length
      ? sorted.length % 2 === 1
        ? sorted[(sorted.length - 1) / 2]
        : (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2
      : null;

    return {
      successful_iterations: successful.length,
      failed_iterations: failed,
      median_time_seconds: fallbackMedian ?? computedMedian,
      avg_time_seconds: avg(times),
      min_time_seconds: sorted.length ? sorted[0] : null,
      max_time_seconds: sorted.length ? sorted[sorted.length - 1] : null,
      avg_cpu_percent: avg(cpus),
      peak_cpu_percent: cpus.length ? Math.max(...cpus) : null,
      avg_memory_mb: avg(mems),
      peak_memory_mb: mems.length ? Math.max(...mems) : null,
    };
  }

  async function buildRunReportData(runId) {
    const targetId = Number(runId);
    const run = benchmarkRuns.find((item) => item.id === targetId);
    const details = await getBenchmarkRunResults(targetId);

    const projectName =
      details.project_name ||
      projectList.find((p) => p.id === (details.project_id ?? run?.project_id))?.name ||
      `Project #${details.project_id ?? run?.project_id ?? ""}`;

    const baselineId = details.baseline_version_id ?? run?.baseline_version_id;
    const candidateId = details.candidate_version_id ?? run?.candidate_version_id;
    const baselineName =
      details.baseline_version_name ||
      run?.baseline_version_name ||
      `Version #${baselineId}`;
    const candidateName =
      details.candidate_version_name ||
      run?.candidate_version_name ||
      `Version #${candidateId}`;

    const results = details.results || [];
    const baselineRows = results.filter((r) => r.version_id === baselineId);
    const candidateRows = results.filter((r) => r.version_id === candidateId);

    const baselineStats =
      details.analytics?.baseline ||
      summarizeRowsLocally(baselineRows, details.baseline_median_seconds);
    const candidateStats =
      details.analytics?.candidate ||
      summarizeRowsLocally(candidateRows, details.candidate_median_seconds);

    const diff = (a, b) =>
      a !== null && a !== undefined && b !== null && b !== undefined
        ? Number(a) - Number(b)
        : null;

    const delta = details.analytics?.delta || {
      execution_time_seconds: diff(
        candidateStats.median_time_seconds,
        baselineStats.median_time_seconds,
      ),
      execution_time_percent: details.regression_percent,
      cpu_percent_diff: diff(
        candidateStats.avg_cpu_percent,
        baselineStats.avg_cpu_percent,
      ),
      memory_mb_diff: diff(
        candidateStats.avg_memory_mb,
        baselineStats.avg_memory_mb,
      ),
    };

    return {
      runId: targetId,
      projectName,
      baselineId,
      candidateId,
      baselineName,
      candidateName,
      iterations: details.iterations ?? run?.iterations ?? "—",
      regressionThreshold:
        details.regression_threshold ?? run?.regression_threshold ?? 0,
      status: details.status ?? run?.status ?? "Unknown",
      createdAt: details.created_at ?? run?.created_at ?? "",
      baselineStats,
      candidateStats,
      delta,
      results,
    };
  }

  const handleExportRunCSV = async (runId = effectiveReportRunId) => {
    if (!runId) return;
    setExportingReport(true);
    setReportError("");

    try {
      const report = await buildRunReportData(runId);
      const escapeCell = (value) =>
        `"${String(value ?? "").replace(/"/g, '""')}"`;
      const toCsvLine = (cells) => cells.map(escapeCell).join(",");

      const lines = [
        toCsvLine(["perfTrack Benchmark & Analytics Report"]),
        toCsvLine(["Generated At", new Date().toISOString()]),
        "",
        toCsvLine(["Run Summary"]),
        toCsvLine(["Run ID", report.runId]),
        toCsvLine(["Project", report.projectName]),
        toCsvLine(["Baseline Version", `${report.baselineName} (#${report.baselineId})`]),
        toCsvLine(["Candidate Version", `${report.candidateName} (#${report.candidateId})`]),
        toCsvLine(["Iterations Configured", report.iterations]),
        toCsvLine(["Regression Threshold (%)", report.regressionThreshold]),
        toCsvLine(["Status", report.status]),
        toCsvLine(["Created At", report.createdAt]),
        "",
        toCsvLine(["Run-Specific Analytics", "Baseline", "Candidate", "Delta / Change"]),
        toCsvLine([
          "Median Execution Time (s)",
          formatMetric(report.baselineStats.median_time_seconds, 4),
          formatMetric(report.candidateStats.median_time_seconds, 4),
          formatSignedMetric(report.delta.execution_time_seconds, 4, "s"),
        ]),
        toCsvLine([
          "Regression / Time Change (%)",
          "—",
          "—",
          formatSignedMetric(report.delta.execution_time_percent, 2, "%"),
        ]),
        toCsvLine([
          "Average Execution Time (s)",
          formatMetric(report.baselineStats.avg_time_seconds, 4),
          formatMetric(report.candidateStats.avg_time_seconds, 4),
          formatSignedMetric(
            report.candidateStats.avg_time_seconds != null &&
              report.baselineStats.avg_time_seconds != null
              ? report.candidateStats.avg_time_seconds -
              report.baselineStats.avg_time_seconds
              : null,
            4,
            "s",
          ),
        ]),
        toCsvLine([
          "Min / Max Execution Time (s)",
          `${formatMetric(report.baselineStats.min_time_seconds, 4)} / ${formatMetric(report.baselineStats.max_time_seconds, 4)}`,
          `${formatMetric(report.candidateStats.min_time_seconds, 4)} / ${formatMetric(report.candidateStats.max_time_seconds, 4)}`,
          "—",
        ]),
        toCsvLine([
          "Average CPU (%)",
          formatMetric(report.baselineStats.avg_cpu_percent, 2),
          formatMetric(report.candidateStats.avg_cpu_percent, 2),
          formatSignedMetric(report.delta.cpu_percent_diff, 2, "%"),
        ]),
        toCsvLine([
          "Peak CPU (%)",
          formatMetric(report.baselineStats.peak_cpu_percent, 2),
          formatMetric(report.candidateStats.peak_cpu_percent, 2),
          "—",
        ]),
        toCsvLine([
          "Average Memory (MB)",
          formatMetric(report.baselineStats.avg_memory_mb, 2),
          formatMetric(report.candidateStats.avg_memory_mb, 2),
          formatSignedMetric(report.delta.memory_mb_diff, 2, " MB"),
        ]),
        toCsvLine([
          "Peak Memory (MB)",
          formatMetric(report.baselineStats.peak_memory_mb, 2),
          formatMetric(report.candidateStats.peak_memory_mb, 2),
          "—",
        ]),
        toCsvLine([
          "Successful / Failed Iterations",
          `${report.baselineStats.successful_iterations} / ${report.baselineStats.failed_iterations}`,
          `${report.candidateStats.successful_iterations} / ${report.candidateStats.failed_iterations}`,
          "—",
        ]),
        "",
        toCsvLine([
          "Role",
          "Version",
          "Iteration",
          "Execution Time (s)",
          "CPU (%)",
          "Memory (MB)",
          "Status",
          "Notes",
        ]),
        ...report.results.map((r) => {
          const isBaseline = r.version_id === report.baselineId;
          return toCsvLine([
            isBaseline ? "Baseline" : "Candidate",
            isBaseline ? report.baselineName : report.candidateName,
            r.iteration_number,
            r.execution_time_seconds ?? "",
            r.cpu_percent ?? "",
            r.memory_mb ?? "",
            r.success ? "Success" : "Failed",
            r.error_message || "",
          ]);
        }),
      ];

      const blob = new Blob([lines.join("\n")], {
        type: "text/csv;charset=utf-8;",
      });

      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `perfTrack-run-${report.runId}-report.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setReportError(error.message || "Could not generate CSV report.");
    } finally {
      setExportingReport(false);
    }
  };

  const handleExportRunPDF = async (runId = effectiveReportRunId) => {
    if (!runId) return;
    setExportingReport(true);
    setReportError("");

    try {
      const report = await buildRunReportData(runId);
      const doc = new jsPDF();

      doc.setFontSize(18);
      doc.text(`perfTrack Benchmark Report — Run #${report.runId}`, 14, 18);

      doc.setFontSize(10);
      doc.text(
        `Project: ${report.projectName} | ${report.baselineName} -> ${report.candidateName}`,
        14,
        26,
      );
      doc.text(`Generated: ${new Date().toLocaleString()}`, 14, 32);

      autoTable(doc, {
        startY: 38,
        head: [["Configuration & Verdict", "Value"]],
        body: [
          ["Run ID", `#${report.runId}`],
          ["Project", report.projectName],
          ["Baseline Version", `${report.baselineName} (#${report.baselineId})`],
          ["Candidate Version", `${report.candidateName} (#${report.candidateId})`],
          ["Iterations Configured", String(report.iterations)],
          ["Regression Threshold", `${report.regressionThreshold}%`],
          ["Status / Verdict", report.status],
          [
            "Regression / Time Change",
            formatSignedMetric(report.delta.execution_time_percent, 2, "%"),
          ],
        ],
        styles: { fontSize: 8 },
        headStyles: { fillColor: [37, 99, 235] },
      });

      autoTable(doc, {
        startY: doc.lastAutoTable.finalY + 8,
        head: [["Analytics Metric", "Baseline", "Candidate", "Delta / Change"]],
        body: [
          [
            "Median Execution Time (s)",
            formatMetric(report.baselineStats.median_time_seconds, 4),
            formatMetric(report.candidateStats.median_time_seconds, 4),
            formatSignedMetric(report.delta.execution_time_seconds, 4, "s"),
          ],
          [
            "Average Execution Time (s)",
            formatMetric(report.baselineStats.avg_time_seconds, 4),
            formatMetric(report.candidateStats.avg_time_seconds, 4),
            formatSignedMetric(
              report.candidateStats.avg_time_seconds != null &&
                report.baselineStats.avg_time_seconds != null
                ? report.candidateStats.avg_time_seconds -
                report.baselineStats.avg_time_seconds
                : null,
              4,
              "s",
            ),
          ],
          [
            "Min Execution Time (s)",
            formatMetric(report.baselineStats.min_time_seconds, 4),
            formatMetric(report.candidateStats.min_time_seconds, 4),
            "—",
          ],
          [
            "Max Execution Time (s)",
            formatMetric(report.baselineStats.max_time_seconds, 4),
            formatMetric(report.candidateStats.max_time_seconds, 4),
            "—",
          ],
          [
            "Average CPU (%)",
            formatMetric(report.baselineStats.avg_cpu_percent, 2, "%"),
            formatMetric(report.candidateStats.avg_cpu_percent, 2, "%"),
            formatSignedMetric(report.delta.cpu_percent_diff, 2, "%"),
          ],
          [
            "Peak CPU (%)",
            formatMetric(report.baselineStats.peak_cpu_percent, 2, "%"),
            formatMetric(report.candidateStats.peak_cpu_percent, 2, "%"),
            "—",
          ],
          [
            "Average Memory (MB)",
            formatMetric(report.baselineStats.avg_memory_mb, 2, " MB"),
            formatMetric(report.candidateStats.avg_memory_mb, 2, " MB"),
            formatSignedMetric(report.delta.memory_mb_diff, 2, " MB"),
          ],
          [
            "Peak Memory (MB)",
            formatMetric(report.baselineStats.peak_memory_mb, 2, " MB"),
            formatMetric(report.candidateStats.peak_memory_mb, 2, " MB"),
            "—",
          ],
          [
            "Successful / Failed Iterations",
            `${report.baselineStats.successful_iterations} / ${report.baselineStats.failed_iterations}`,
            `${report.candidateStats.successful_iterations} / ${report.candidateStats.failed_iterations}`,
            "—",
          ],
        ],
        styles: { fontSize: 8 },
        headStyles: { fillColor: [37, 99, 235] },
      });

      autoTable(doc, {
        startY: doc.lastAutoTable.finalY + 8,
        head: [[
          "Role",
          "Version",
          "Iter",
          "Time (s)",
          "CPU (%)",
          "RAM (MB)",
          "Result",
          "Notes",
        ]],
        body: report.results.map((r) => {
          const isBaseline = r.version_id === report.baselineId;
          return [
            isBaseline ? "Baseline" : "Candidate",
            isBaseline ? report.baselineName : report.candidateName,
            r.iteration_number,
            formatMetric(r.execution_time_seconds, 4),
            formatMetric(r.cpu_percent, 2),
            formatMetric(r.memory_mb, 2),
            r.success ? "Success" : "Failed",
            r.error_message || "—",
          ];
        }),
        styles: { fontSize: 7.5 },
        headStyles: { fillColor: [37, 99, 235] },
      });

      doc.save(`perfTrack-run-${report.runId}-report.pdf`);
    } catch (error) {
      setReportError(error.message || "Could not generate PDF report.");
    } finally {
      setExportingReport(false);
    }
  };

  async function handleAuthSubmit(event) {
    event.preventDefault();
    setAuthError("");
    setAuthSubmitting(true);

    try {
      if (authMode === "register") {
        if (!authUsername.trim() || !authEmail.trim() || !authPassword) {
          setAuthError("Username, email, and password are required.");
          setAuthSubmitting(false);
          return;
        }
        const data = await registerDeveloper({
          username: authUsername.trim(),
          email: authEmail.trim(),
          full_name: authFullName.trim() || null,
          password: authPassword,
        });
        resetWorkspaceState();
        setProjectsLoading(true);
        setRunsLoading(true);
        setCurrentUser(data.user);
      } else {
        if (!authIdentifier.trim() || !authPassword) {
          setAuthError("Enter your username/email and password.");
          setAuthSubmitting(false);
          return;
        }
        const data = await loginDeveloper({
          identifier: authIdentifier.trim(),
          password: authPassword,
        });
        resetWorkspaceState();
        setProjectsLoading(true);
        setRunsLoading(true);
        setCurrentUser(data.user);
      }
      setAuthPassword("");
    } catch (error) {
      setAuthError(error.message || "Authentication failed.");
    } finally {
      setAuthSubmitting(false);
    }
  }

  async function handleLogout() {
    await logoutDeveloper();
    setCurrentUser(null);
    resetWorkspaceState();
  }

  async function handleViewRun(run) {
    setSelectedRun(run);
    setSelectedReportRunId(String(run.id));
    setSelectedRunResults(null);
    setResultsError("");
    setResultsLoading(true);

    try {
      const result = await getBenchmarkRunResults(run.id);
      setSelectedRunResults(result);
    } catch (error) {
      setResultsError(error.message || "Could not load benchmark results.");
    } finally {
      setResultsLoading(false);
    }
  }

  const developerInitials = currentUser
    ? (currentUser.full_name || currentUser.username || "DT")
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0].toUpperCase())
      .join("")
    : "DT";

  if (authChecking) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <div className="auth-brand">
            <div className="brand-icon">p</div>
            <div>
              <h2>perfTrack</h2>
              <span>BENCHMARK ENGINE</span>
            </div>
          </div>
          <p className="auth-subtitle">Restoring your developer session...</p>
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <div className="auth-brand">
            <div className="brand-icon">p</div>
            <div>
              <h2>perfTrack</h2>
              <span>BENCHMARK ENGINE</span>
            </div>
          </div>

          <h1>
            {authMode === "login"
              ? "Developer Sign In"
              : "Create Developer Account"}
          </h1>
          <p className="auth-subtitle">
            {authMode === "login"
              ? "Sign in to access your isolated benchmarking workspace."
              : "Register a developer account with private projects and benchmark sessions."}
          </p>

          <div className="auth-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={authMode === "login"}
              className={`auth-tab ${authMode === "login" ? "active" : ""}`}
              onClick={() => {
                setAuthMode("login");
                setAuthError("");
              }}
            >
              Sign In
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={authMode === "register"}
              className={`auth-tab ${authMode === "register" ? "active" : ""}`}
              onClick={() => {
                setAuthMode("register");
                setAuthError("");
              }}
            >
              Create Account
            </button>
          </div>

          <form className="auth-form" onSubmit={handleAuthSubmit}>
            {authMode === "login" ? (
              <>
                <label htmlFor="auth-identifier">Username or Email</label>
                <input
                  id="auth-identifier"
                  type="text"
                  autoComplete="username"
                  placeholder="developer or dev@example.com"
                  value={authIdentifier}
                  onChange={(e) => setAuthIdentifier(e.target.value)}
                />
              </>
            ) : (
              <>
                <label htmlFor="auth-username">Username</label>
                <input
                  id="auth-username"
                  type="text"
                  autoComplete="username"
                  placeholder="e.g. john_dev"
                  value={authUsername}
                  onChange={(e) => setAuthUsername(e.target.value)}
                />

                <label htmlFor="auth-email">Email</label>
                <input
                  id="auth-email"
                  type="email"
                  autoComplete="email"
                  placeholder="dev@example.com"
                  value={authEmail}
                  onChange={(e) => setAuthEmail(e.target.value)}
                />

                <label htmlFor="auth-fullname">Full Name (optional)</label>
                <input
                  id="auth-fullname"
                  type="text"
                  autoComplete="name"
                  placeholder="Your name"
                  value={authFullName}
                  onChange={(e) => setAuthFullName(e.target.value)}
                />
              </>
            )}

            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              type="password"
              autoComplete={
                authMode === "login" ? "current-password" : "new-password"
              }
              placeholder={
                authMode === "login"
                  ? "Enter your password"
                  : "At least 6 characters"
              }
              value={authPassword}
              onChange={(e) => setAuthPassword(e.target.value)}
            />

            {authError && (
              <p className="form-error" role="alert">
                {authError}
              </p>
            )}

            <button
              type="submit"
              className="primary-button auth-submit"
              disabled={authSubmitting}
            >
              {authSubmitting
                ? "Please wait..."
                : authMode === "login"
                  ? "Sign In"
                  : "Create Account"}
            </button>
          </form>

          <div className="auth-status-footer">
            <span className="status-dot" />
            <span>API: {apiMessage}</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">p</div>
          <div>
            <h2>perfTrack</h2>
            <span>BENCHMARK ENGINE</span>
          </div>
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav aria-label="Workspace navigation">
          <a
            className={`nav-item ${activeSection === "dashboard" ? "active" : ""}`}
            href="#dashboard"
            aria-current={activeSection === "dashboard" ? "location" : undefined}
            onClick={(event) => navigateToSection(event, "dashboard")}
          >
            <span>▦</span> Dashboard
          </a>

          <a
            className={`nav-item ${activeSection === "projects" ? "active" : ""}`}
            href="#projects"
            aria-current={activeSection === "projects" ? "location" : undefined}
            onClick={(event) => navigateToSection(event, "projects")}
          >
            <span>◫</span> Projects
          </a>

          <a
            className={`nav-item ${activeSection === "benchmarks" ? "active" : ""}`}
            href="#benchmarks"
            aria-current={activeSection === "benchmarks" ? "location" : undefined}
            onClick={(event) => navigateToSection(event, "benchmarks")}
          >
            <span>◷</span> Benchmark Runs
          </a>

          <a
            className={`nav-item ${activeSection === "analytics" ? "active" : ""}`}
            href="#analytics"
            aria-current={activeSection === "analytics" ? "location" : undefined}
            onClick={(event) => navigateToSection(event, "analytics")}
          >
            <span>⌁</span> Analytics
          </a>

          <a
            className={`nav-item ${activeSection === "reports" ? "active" : ""}`}
            href="#reports"
            aria-current={activeSection === "reports" ? "location" : undefined}
            onClick={(event) => navigateToSection(event, "reports")}
          >
            <span>▤</span> Reports
          </a>
        </nav>
        <div className="sidebar-bottom">
          <div className="system-status">
            <span className="status-dot" />
            <div>
              <strong>System operational</strong>
              <small>Benchmark engine ready</small>
            </div>
          </div>

          <div className="profile">
            <div className="avatar">{developerInitials}</div>
            <div className="profile-info">
              <strong>{currentUser.full_name || currentUser.username}</strong>
              <small>@{currentUser.username}</small>
            </div>
            <button
              type="button"
              className="logout-button"
              onClick={handleLogout}
              title="Sign out"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>
      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>Dashboard</strong>
          </div>

          <div className="topbar-right">
            <span className="environment">
              <span className="status-dot" />
              {apiMessage}
            </span>

            <button
              type="button"
              className="secondary-button"
              onClick={handleLogout}
            >
              Sign out
            </button>

            <div className="avatar" title={currentUser.email}>
              {developerInitials}
            </div>
          </div>
        </header>
        <section className="page-heading" id="dashboard">
          <div>
            <div className="eyebrow">PERFORMANCE OVERVIEW</div>
            <h1>Dashboard</h1>
            <p>Monitor, compare, and optimize your software performance.</p>
          </div>

          <button
            className="primary-button"
            onClick={() =>
              document.getElementById("projects")?.scrollIntoView({
                behavior: "smooth",
              })
            }
          >
            <span>＋</span> New benchmark
          </button>
        </section>

        <section className="metrics-grid">
          {metrics.map((metric) => (
            <article className="metric-card" key={metric.label}>
              <p className="metric-label">{metric.label}</p>
              <h2
                className={
                  metric.warning
                    ? "metric-value warning"
                    : metric.positive
                      ? "metric-value positive"
                      : "metric-value"
                }
              >
                {metric.value}
              </h2>
              <p className="metric-detail">{metric.detail}</p>
            </article>
          ))}
        </section>

        <section className="projects-section" id="projects">
          <form className="create-project-form" onSubmit={handleCreateProject}>
            <h3>Create a New Project</h3>

            <input
              type="text"
              placeholder="Enter project name"
              value={projectName}
              onChange={(event) => setProjectName(event.target.value)}
            />

            <textarea
              placeholder="Enter project description"
              value={projectDescription}
              onChange={(event) => setProjectDescription(event.target.value)}
              rows="3"
            />

            {createError && <p role="alert">{createError}</p>}

            <button type="submit" disabled={creatingProject}>
              {creatingProject ? "Creating..." : "Create Project"}
            </button>
          </form>

          <div className="section-heading">
            <div>
              <h2>Projects</h2>
              <p>Manage your performance benchmarking projects.</p>
            </div>
            <button className="secondary-button">View all</button>
          </div>

          <div className="projects-grid">
            {projectsLoading && <p>Loading projects...</p>}

            {!projectsLoading && projectsError && (
              <p role="alert">{projectsError}</p>
            )}

            {!projectsLoading && !projectsError && projectList.length === 0 && (
              <p>No projects yet. Create your first project to get started.</p>
            )}

            {!projectsLoading &&
              !projectsError &&
              projectList.map((project) => (
                <article className="project-card" key={project.id}>
                  <div className="project-card-top">
                    <div className="project-icon">▦</div>
                    <span
                      className={`project-status ${project.status.toLowerCase()}`}
                    >
                      {project.status}
                    </span>
                  </div>

                  <h3>{project.name}</h3>

                  <p className="project-description">{project.description}</p>

                  <div className="project-card-footer">
                    <span>{project.runs} benchmark runs</span>
                    <span aria-hidden="true">→</span>
                  </div>
                </article>
              ))}
          </div>
        </section>

        <section className="versions-section" id="versions">
          <div className="section-heading">
            <div>
              <h2>Version Management</h2>
              <p>Manage versions of your benchmark projects.</p>
            </div>
          </div>

          <div className="version-panel">
            <label htmlFor="project-select">Select Project</label>

            <select
              id="project-select"
              value={selectedProjectId}
              onChange={(event) => setSelectedProjectId(event.target.value)}
            >
              <option value="">Choose a project</option>
              {projectList.map((project) => (
                <option key={project.id} value={String(project.id)}>
                  {project.name}
                </option>
              ))}
            </select>

            <form onSubmit={handleCreateVersion}>
              <label htmlFor="version-name">New Version Name</label>

              <input
                id="version-name"
                type="text"
                placeholder="Example: v1.0"
                value={versionName}
                onChange={(event) => setVersionName(event.target.value)}
              />

              <button
                type="submit"
                disabled={creatingVersion || !selectedProjectId}
              >
                {creatingVersion ? "Creating..." : "Add Version"}
              </button>
            </form>

            {versionError && <p role="alert">{versionError}</p>}

            <h3>Upload Project ZIP</h3>
            <p className="form-hint">
              Upload any project ZIP archive (with or without a benchmark folder).
            </p>

            <form
              onSubmit={handleUploadVersion}
              className="upload-version-form"
            >
              <label htmlFor="version-select">Select Version</label>

              <select
                id="version-select"
                value={selectedVersionId}
                onChange={(event) => setSelectedVersionId(event.target.value)}
              >
                <option value="">Choose a version</option>

                {versions.map((version) => (
                  <option key={version.id} value={String(version.id)}>
                    {version.version_name}
                  </option>
                ))}
              </select>

              <label htmlFor="zip-file">Choose ZIP Archive</label>

              <input
                id="zip-file"
                type="file"
                accept=".zip,application/zip"
                onChange={(event) => {
                  setZipFile(event.target.files[0] || null);
                  setUploadError("");
                  setUploadMessage("");
                }}
              />

              {uploadError && <p role="alert">{uploadError}</p>}
              {uploadMessage && (
                <p className="upload-success">{uploadMessage}</p>
              )}

              <button
                type="submit"
                disabled={uploadingZip || !selectedVersionId || !zipFile}
              >
                {uploadingZip ? "Uploading..." : "Upload ZIP"}
              </button>
            </form>

            <h3>Existing Versions</h3>

            {versionsLoading && <p>Loading versions...</p>}

            {!versionsLoading && versions.length === 0 && (
              <p>No versions available for this project yet.</p>
            )}

            {!versionsLoading && versions.length > 0 && (
              <ul className="version-list">
                {versions.map((version) => (
                  <li key={version.id}>
                    <span>{version.version_name}</span>
                    <span>Version #{version.id}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <section className="runs-section" id="benchmarks">
          <div className="section-heading">
            <div>
              <h2>Recent Benchmark Runs</h2>
              <p>Review performance comparisons from recent runs.</p>
            </div>
            <button className="secondary-button">View history</button>
          </div>

          <div className="table-container">
            <div className="run-filters">
              <input
                type="text"
                placeholder="Search by project name or run ID..."
                value={runSearch}
                onChange={(e) => setRunSearch(e.target.value)}
              />

              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="All">All statuses</option>
                <option value="Pending">Pending</option>
                <option value="Running">Running</option>
                <option value="Completed">Completed</option>
                <option value="Failed">Failed</option>
                <option value="Regression Detected">Regression Detected</option>
              </select>
            </div>
            <table className="runs-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Version comparison</th>
                  <th>Execution time</th>
                  <th>Change</th>
                  <th>Status</th>
                  <th>Details</th>
                </tr>
              </thead>

              <tbody>
                {runsLoading && (
                  <tr>
                    <td colSpan="6">Loading benchmark runs...</td>
                  </tr>
                )}

                {runsError && (
                  <tr>
                    <td colSpan="6">{runsError}</td>
                  </tr>
                )}

                {!runsLoading && !runsError && filteredRuns.length === 0 && (
                  <tr>
                    <td colSpan="6">No matching benchmark runs found.</td>
                  </tr>
                )}

                {filteredRuns.map((run) => (
                  <tr key={run.id}>
                    <td className="run-project">
                      {run.project_name ||
                        projectList.find(
                          (project) => project.id === run.project_id,
                        )?.name ||
                        `Project #${run.project_id}`}
                    </td>

                    <td>
                      {run.baseline_version_name ||
                        `Version #${run.baseline_version_id}`}{" "}
                      →{" "}
                      {run.candidate_version_name ||
                        `Version #${run.candidate_version_id}`}
                    </td>

                    <td>
                      {run.baseline_median_seconds != null &&
                        run.candidate_median_seconds != null
                        ? `${run.baseline_median_seconds.toFixed(3)}s → ${run.candidate_median_seconds.toFixed(3)}s`
                        : "Pending"}
                    </td>

                    <td>
                      {run.regression_percent != null
                        ? `${run.regression_percent > 0 ? "+" : ""}${run.regression_percent.toFixed(2)}%`
                        : "Pending"}
                    </td>

                    <td>
                      <span
                        className={`run-status ${run.status.toLowerCase()}`}
                      >
                        {run.status}
                      </span>
                    </td>
                    <td>
                      <div className="run-row-actions">
                        <button type="button" onClick={() => handleViewRun(run)}>
                          View
                        </button>
                        <button
                          type="button"
                          onClick={() => handleExportRunCSV(run.id)}
                          disabled={exportingReport}
                        >
                          CSV
                        </button>
                        <button
                          type="button"
                          onClick={() => handleExportRunPDF(run.id)}
                          disabled={exportingReport}
                        >
                          PDF
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {activeSelectedRun && (
              <div className="benchmark-config-panel">
                <h3>Benchmark Run Details</h3>

                <p>
                  <strong>Run ID:</strong> {activeSelectedRun.id}
                </p>
                <p>
                  <strong>Project:</strong>{" "}
                  {activeSelectedRun.project_name ||
                    `Project #${activeSelectedRun.project_id}`}
                </p>
                <p>
                  <strong>Baseline Version:</strong>{" "}
                  {activeSelectedRun.baseline_version_name ||
                    activeSelectedRun.baseline_version_id}
                </p>
                <p>
                  <strong>Candidate Version:</strong>{" "}
                  {activeSelectedRun.candidate_version_name ||
                    activeSelectedRun.candidate_version_id}
                </p>
                <p>
                  <strong>Iterations:</strong> {activeSelectedRun.iterations}
                </p>
                <p>
                  <strong>Regression Threshold:</strong>{" "}
                  {activeSelectedRun.regression_threshold}%
                </p>
                <p>
                  <strong>Status:</strong> {activeSelectedRun.status}
                </p>
                {resultsLoading && <p>Loading benchmark results...</p>}

                {resultsError && <p role="alert">{resultsError}</p>}

                {selectedRunResults && (
                  <div>
                    <h3>Benchmark Results</h3>

                    <p>
                      <strong>Baseline median:</strong>{" "}
                      {selectedRunResults.baseline_median_seconds ??
                        "Not available"}{" "}
                      seconds
                    </p>
                    <p>
                      <strong>Candidate median:</strong>{" "}
                      {selectedRunResults.candidate_median_seconds ??
                        "Not available"}{" "}
                      seconds
                    </p>
                    <p>
                      <strong>Regression:</strong>{" "}
                      {selectedRunResults.regression_percent == null
                        ? "Not available"
                        : `${selectedRunResults.regression_percent.toFixed(2)}%`}
                    </p>

                    <h4>Iterations</h4>
                    <table className="runs-table">
                      <thead>
                        <tr>
                          <th>Version ID</th>
                          <th>Iteration</th>
                          <th>Execution time (s)</th>
                          <th>CPU (%)</th>
                          <th>Memory (MB)</th>
                          <th>Result</th>
                          <th>Notes</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedRunResults.results.map((result) => (
                          <tr key={result.id}>
                            <td>{result.version_id}</td>
                            <td>{result.iteration_number}</td>
                            <td>{result.execution_time_seconds ?? "—"}</td>
                            <td>{result.cpu_percent ?? "—"}</td>
                            <td>{result.memory_mb ?? "—"}</td>
                            <td>{result.success ? "Success" : "Failed"}</td>
                            <td>{result.error_message || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                <div className="report-actions">
                  <button
                    type="button"
                    className="primary-button"
                    onClick={() => handleExportRunCSV(activeSelectedRun.id)}
                    disabled={exportingReport}
                  >
                    Export Run CSV
                  </button>
                  <button
                    type="button"
                    className="primary-button"
                    onClick={() => handleExportRunPDF(activeSelectedRun.id)}
                    disabled={exportingReport}
                  >
                    Export Run PDF
                  </button>
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => setSelectedRun(null)}
                  >
                    Close Details
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>

        <section className="benchmark-config-section" id="benchmark-config">
          <div className="section-heading">
            <div>
              <h2>New Benchmark</h2>
              <p>Configure a performance comparison between two versions.</p>
            </div>
          </div>

          <div className="benchmark-config-panel">
            <form onSubmit={handleCreateBenchmark}>
              <label htmlFor="benchmark-project">Select Project</label>

              <select
                id="benchmark-project"
                value={selectedProjectId}
                onChange={(event) => {
                  setSelectedProjectId(event.target.value);
                  setBaselineVersionId("");
                  setCandidateVersionId("");
                }}
              >
                <option value="">Choose a project</option>

                {projectList.map((project) => (
                  <option key={project.id} value={String(project.id)}>
                    {project.name}
                  </option>
                ))}
              </select>

              <div className="benchmark-version-grid">
                <div>
                  <label htmlFor="baseline-version">Baseline Version</label>

                  <select
                    id="baseline-version"
                    value={baselineVersionId}
                    onChange={(event) =>
                      setBaselineVersionId(event.target.value)
                    }
                  >
                    <option value="">Select baseline</option>

                    {versions.map((version) => (
                      <option key={version.id} value={String(version.id)}>
                        {version.version_name} (#{version.id})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="candidate-version">Candidate Version</label>

                  <select
                    id="candidate-version"
                    value={candidateVersionId}
                    onChange={(event) =>
                      setCandidateVersionId(event.target.value)
                    }
                  >
                    <option value="">Select candidate</option>

                    {versions.map((version) => (
                      <option key={version.id} value={String(version.id)}>
                        {version.version_name} (#{version.id})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="benchmark-version-grid">
                <div>
                  <label htmlFor="iterations">Benchmark Iterations</label>

                  <input
                    id="iterations"
                    type="number"
                    min="1"
                    max="100"
                    value={iterations}
                    onChange={(event) => setIterations(event.target.value)}
                  />
                </div>

                <div>
                  <label htmlFor="regression-threshold">
                    Regression Threshold (%)
                  </label>

                  <input
                    id="regression-threshold"
                    type="number"
                    min="0"
                    max="100"
                    step="0.1"
                    value={regressionThreshold}
                    onChange={(event) =>
                      setRegressionThreshold(event.target.value)
                    }
                  />
                </div>
              </div>

              {benchmarkError && (
                <p className="form-error" role="alert">
                  {benchmarkError}
                </p>
              )}

              {benchmarkMessage && (
                <p className="upload-success" role="status">
                  {benchmarkMessage}
                </p>
              )}

              <button
                type="submit"
                className="primary-button"
                disabled={
                  creatingBenchmark || !selectedProjectId || versions.length < 2
                }
              >
                {creatingBenchmark
                  ? "Saving Configuration..."
                  : "Create Benchmark Run"}
              </button>

              {versions.length < 2 && selectedProjectId && (
                <p className="form-hint">
                  Create at least two versions before configuring a benchmark.
                </p>
              )}
            </form>
          </div>
        </section>
        <section className="analytics-section" id="analytics">
          <h2>Benchmark Analytics</h2>
          <p>Performance trends across sample versions</p>

          <div className="analytics-grid">
            <div className="analytics-card">
              <h3>Execution Time (seconds)</h3>
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={analyticsData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="version" />
                  <YAxis />
                  <Tooltip />
                  <Line
                    type="monotone"
                    dataKey="executionTime"
                    stroke="#2563eb"
                    strokeWidth={3}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            <div className="analytics-card">
              <h3>CPU Usage (%)</h3>
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={analyticsData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="version" />
                  <YAxis />
                  <Tooltip />
                  <Line
                    type="monotone"
                    dataKey="cpu"
                    stroke="#16a34a"
                    strokeWidth={3}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            <div className="analytics-card">
              <h3>RAM Usage (MB)</h3>
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={analyticsData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="version" />
                  <YAxis />
                  <Tooltip />
                  <Line
                    type="monotone"
                    dataKey="ram"
                    stroke="#9333ea"
                    strokeWidth={3}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        <section className="reports-section" id="reports">
          <div className="section-heading">
            <div>
              <h2>Reports</h2>
              <p>Export benchmark run history for review and record keeping.</p>
            </div>
          </div>

          <div className="benchmark-config-panel">
            <p>
              Select a specific benchmark run to export its full regression summary,
              CPU/RAM/latency analytics, and per-iteration measurements as CSV or PDF.
            </p>

            <label htmlFor="report-run-select">Select Benchmark Run</label>
            <select
              id="report-run-select"
              value={effectiveReportRunId}
              onChange={(event) => {
                setSelectedReportRunId(event.target.value);
                setReportError("");
              }}
              disabled={benchmarkRuns.length === 0}
            >
              {benchmarkRuns.length === 0 ? (
                <option value="">No benchmark runs available</option>
              ) : (
                benchmarkRuns.map((run) => {
                  const projectLabel =
                    run.project_name ||
                    projectList.find((p) => p.id === run.project_id)?.name ||
                    `Project #${run.project_id}`;
                  const baselineLabel =
                    run.baseline_version_name || `v#${run.baseline_version_id}`;
                  const candidateLabel =
                    run.candidate_version_name || `v#${run.candidate_version_id}`;
                  return (
                    <option key={run.id} value={String(run.id)}>
                      Run #{run.id} — {projectLabel} ({baselineLabel} →{" "}
                      {candidateLabel}) — {run.status}
                    </option>
                  );
                })
              )}
            </select>

            {reportError && (
              <p className="form-error" role="alert">
                {reportError}
              </p>
            )}

            <div className="report-actions">
              <button
                type="button"
                className="primary-button"
                onClick={() => handleExportRunCSV(effectiveReportRunId)}
                disabled={!effectiveReportRunId || exportingReport}
              >
                {exportingReport ? "Preparing..." : "Export Run CSV"}
              </button>
              <button
                type="button"
                className="primary-button"
                onClick={() => handleExportRunPDF(effectiveReportRunId)}
                disabled={!effectiveReportRunId || exportingReport}
              >
                {exportingReport ? "Preparing..." : "Export Run PDF"}
              </button>
            </div>
            {benchmarkRuns.length === 0 && (
              <p className="form-hint">There are no benchmark runs to export yet.</p>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}

export default App;
