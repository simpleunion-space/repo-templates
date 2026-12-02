namespace {{WORKERAPP_NAME}};

/// <summary>
/// Keeps the generated worker process alive until the host requests shutdown.
/// Replace this neutral loop with the application's background workload.
/// </summary>
public sealed class Worker : global::Microsoft.Extensions.Hosting.BackgroundService
{
    private static readonly global::System.Action<global::Microsoft.Extensions.Logging.ILogger, string, global::System.Exception?>
        WorkerStarted = global::Microsoft.Extensions.Logging.LoggerMessage.Define<string>(
            global::Microsoft.Extensions.Logging.LogLevel.Information,
            new global::Microsoft.Extensions.Logging.EventId(1, nameof(WorkerStarted)),
            "{ProjectName} worker started.");

    private static readonly global::System.Action<global::Microsoft.Extensions.Logging.ILogger, string, global::System.Exception?>
        WorkerStopped = global::Microsoft.Extensions.Logging.LoggerMessage.Define<string>(
            global::Microsoft.Extensions.Logging.LogLevel.Information,
            new global::Microsoft.Extensions.Logging.EventId(2, nameof(WorkerStopped)),
            "{ProjectName} worker stopped.");

    private readonly global::Microsoft.Extensions.Logging.ILogger<Worker> _logger;

    /// <summary>
    /// Creates the worker with the host logger.
    /// </summary>
    public Worker(global::Microsoft.Extensions.Logging.ILogger<Worker> logger)
    {
        _logger = logger;
    }

    /// <inheritdoc />
    protected override async global::System.Threading.Tasks.Task ExecuteAsync(
        global::System.Threading.CancellationToken stoppingToken)
    {
        WorkerStarted(_logger, {{PROJECT_IDENTITY_EXPRESSION}}, null);

        try
        {
            await global::System.Threading.Tasks.Task.Delay(
                global::System.Threading.Timeout.InfiniteTimeSpan, stoppingToken);
        }
        catch (global::System.OperationCanceledException) when (stoppingToken.IsCancellationRequested)
        {
            WorkerStopped(_logger, {{PROJECT_IDENTITY_EXPRESSION}}, null);
        }
    }
}
