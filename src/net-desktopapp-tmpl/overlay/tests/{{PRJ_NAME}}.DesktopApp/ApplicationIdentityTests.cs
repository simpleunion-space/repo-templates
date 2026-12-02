using Xunit;

namespace {{PRJ_NAME}}.DesktopApp.Tests;

/// <summary>
/// Verifies the desktop application's initial identity.
/// </summary>
public sealed class ApplicationIdentityTests
{
    /// <summary>
    /// Verifies that the desktop application uses the core project name.
    /// </summary>
    [Fact]
    public void NameUsesTheCoreProjectName()
    {
        Assert.Equal("{{PRJ_NAME}}", global::{{PRJ_NAME}}.DesktopApp.ApplicationIdentity.Name);
    }
}
