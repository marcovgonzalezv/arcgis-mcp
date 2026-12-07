using System;
using System.Threading;

namespace ArcGisMcpAddin
{
    public sealed class JobBusyException : InvalidOperationException
    {
        public JobBusyException(string message) : base(message) { }
    }

    /// <summary>
    /// Tracks a single long-running geoprocessing job, holding its cancellation
    /// token source and the latest progress reported by ArcGIS Pro.
    /// </summary>
    public sealed class JobInfo
    {
        private readonly object _gate = new();
        private string _lastMessage = "";
        private int? _percent;

        public JobInfo(string id, string kind)
        {
            Id = id;
            Kind = kind;
            StartedUtc = DateTime.UtcNow;
        }

        public string Id { get; }
        public string Kind { get; }
        public DateTime StartedUtc { get; }
        public CancellationTokenSource Cts { get; } = new();
        public bool CancelRequested { get; set; }

        public void OnGpEvent(string eventName, object o)
        {
            lock (_gate)
            {
                switch (eventName)
                {
                    case "OnProgressMessage":
                    case "OnMessage":
                        _lastMessage = o?.ToString() ?? "";
                        break;
                    case "OnProgressPos":
                        if (o is int position)
                        {
                            _percent = position;
                        }
                        break;
                }
            }
        }

        public object Snapshot()
        {
            string message;
            int? percent;
            lock (_gate)
            {
                message = _lastMessage;
                percent = _percent;
            }

            return new
            {
                job_id = Id,
                kind = Kind,
                elapsed_s = Math.Round((DateTime.UtcNow - StartedUtc).TotalSeconds, 1),
                percent,
                last_message = message,
                cancel_requested = CancelRequested
            };
        }
    }

    /// <summary>
    /// Coordinates active long-running geoprocessing jobs. Only one tracked job
    /// runs at a time; a second request fails immediately with JobBusyException
    /// rather than queuing silently behind the active run.
    /// </summary>
    public static class JobManager
    {
        private static readonly object Gate = new();
        private static JobInfo? _current;

        public static JobInfo Begin(string? jobId, string kind)
        {
            lock (Gate)
            {
                if (_current != null)
                {
                    throw new JobBusyException(
                        $"Job '{_current.Id}' ({_current.Kind}) is still running. Wait for it to finish, or call cancel_job first.");
                }

                string id = string.IsNullOrWhiteSpace(jobId)
                    ? Guid.NewGuid().ToString("N")[..12]
                    : jobId;
                _current = new JobInfo(id, kind);
                return _current;
            }
        }

        public static void End(JobInfo job)
        {
            lock (Gate)
            {
                if (ReferenceEquals(_current, job))
                {
                    _current = null;
                }
                job.Cts.Dispose();
            }
        }

        public static object? Current()
        {
            JobInfo? job;
            lock (Gate)
            {
                job = _current;
            }
            return job?.Snapshot();
        }

        public static object Cancel(string? jobId)
        {
            lock (Gate)
            {
                var job = _current;
                if (job == null)
                {
                    return new { cancelled = false, message = "No job is running." };
                }

                if (!string.IsNullOrEmpty(jobId) && jobId != job.Id)
                {
                    return new
                    {
                        cancelled = false,
                        message = $"Job '{jobId}' is not running. The active job is '{job.Id}'."
                    };
                }

                job.CancelRequested = true;
                job.Cts.Cancel();
                return new
                {
                    cancelled = true,
                    job_id = job.Id,
                    message = "Cancel requested. The job stops at its next geoprocessing checkpoint."
                };
            }
        }
    }
}
