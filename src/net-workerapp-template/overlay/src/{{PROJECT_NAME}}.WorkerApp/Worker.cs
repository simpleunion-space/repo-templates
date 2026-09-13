using {{PROJECT_NAME}}.Core;

namespace {{PROJECT_NAME}}.WorkerApp;

/// <summary>
/// Keeps the generated worker process alive until the host requests shutdown.
/// Replace this neutral loop with the application's background workload.
/// </summary>
public sealed class Worker : BackgroundService
{
    private static readonly Action<ILogger, string, Exception?> WorkerStarted =
        LoggerMessage.Define<string>(
            LogLevel.Information,
            new EventId(1, nameof(WorkerStarted)),
            "{ProjectName} worker started.");

    private static readonly Action<ILogger, string, Exception?> WorkerStopped =
        LoggerMessage.Define<string>(
            LogLevel.Information,
            new EventId(2, nameof(WorkerStopped)),
            "{ProjectName} worker stopped.");

    private readonly ILogger<Worker> _logger;

    /// <summary>
    /// Creates the worker with the host logger.
    /// </summary>
    public Worker(ILogger<Worker> logger)
    {
        _logger = logger;
    }

    /// <inheritdoc />
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        WorkerStarted(_logger, TemplateMarker.ProjectName, null);

        try
        {
            await Task.Delay(Timeout.InfiniteTimeSpan, stoppingToken);
        }
        catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
        {
            WorkerStopped(_logger, TemplateMarker.ProjectName, null);
        }
    }
}
