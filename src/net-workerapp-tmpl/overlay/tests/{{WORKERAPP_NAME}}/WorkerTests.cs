namespace {{WORKERAPP_NAME}}.Tests;

/// <summary>
/// Verifies the generated worker lifecycle.
/// </summary>
public sealed class WorkerTests
{
    /// <summary>
    /// Verifies that the worker stops when the host requests shutdown.
    /// </summary>
    [global::Xunit.Fact]
    public async global::System.Threading.Tasks.Task StopsWhenHostStops()
    {
        var logger = new StartupLogger();
        using var worker = new global::{{WORKERAPP_NAME}}.Worker(logger);
        using var timeout = new global::System.Threading.CancellationTokenSource(
            global::System.TimeSpan.FromSeconds(5));

        await worker.StartAsync(timeout.Token);
        await logger.Started.Task.WaitAsync(timeout.Token);
        await worker.StopAsync(timeout.Token);
        global::Xunit.Assert.NotNull(worker.ExecuteTask);
        await worker.ExecuteTask.WaitAsync(timeout.Token);
    }

    private sealed class StartupLogger : global::Microsoft.Extensions.Logging.ILogger<global::{{WORKERAPP_NAME}}.Worker>
    {
        public global::System.Threading.Tasks.TaskCompletionSource Started { get; } =
            new(global::System.Threading.Tasks.TaskCreationOptions.RunContinuationsAsynchronously);

        public global::System.IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(global::Microsoft.Extensions.Logging.LogLevel logLevel) => true;

        public void Log<TState>(
            global::Microsoft.Extensions.Logging.LogLevel logLevel,
            global::Microsoft.Extensions.Logging.EventId eventId,
            TState state,
            global::System.Exception? exception,
            global::System.Func<TState, global::System.Exception?, string> formatter)
        {
            if (eventId.Name == "WorkerStarted")
            {
                Started.TrySetResult();
            }
        }
    }
}
