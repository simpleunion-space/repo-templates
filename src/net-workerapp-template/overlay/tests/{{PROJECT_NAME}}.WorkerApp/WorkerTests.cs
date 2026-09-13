using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace {{PROJECT_NAME}}.WorkerApp.Tests;

/// <summary>
/// Verifies the generated worker lifecycle.
/// </summary>
public sealed class WorkerTests
{
    /// <summary>
    /// Verifies that the worker stops when the host requests shutdown.
    /// </summary>
    [Fact]
    public async Task StopsWhenHostStops()
    {
        var worker = new Worker(NullLogger<Worker>.Instance);

        await worker.StartAsync(CancellationToken.None);
        await worker.StopAsync(CancellationToken.None);
    }
}
