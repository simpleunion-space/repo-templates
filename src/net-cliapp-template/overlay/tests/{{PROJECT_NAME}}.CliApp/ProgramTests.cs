using Xunit;

namespace {{PROJECT_NAME}}.CliApp.Tests;

/// <summary>
/// Verifies the command-line application's initial contract.
/// </summary>
public sealed class ProgramTests
{
    /// <summary>
    /// Verifies that the command-line application exposes the core project name.
    /// </summary>
    [Fact]
    public void CreateMessageUsesTheCoreProjectName()
    {
        Assert.Equal("{{PROJECT_NAME}}", CliApp.Program.CreateMessage());
    }
}
