using Xunit;

namespace {{PRJ_NAME}}.CliApp.Tests;

/// <summary>
/// Verifies the command-line application's initial contract.
/// </summary>
public sealed class ProgramTests
{
    /// <summary>
    /// Verifies that the command-line application exposes the generated project name.
    /// </summary>
    [Fact]
    public void CreateMessageUsesTheCoreProjectName()
    {
        Assert.Equal("{{PRJ_NAME}}", global::{{PRJ_NAME}}.CliApp.Program.CreateMessage());
    }
}
