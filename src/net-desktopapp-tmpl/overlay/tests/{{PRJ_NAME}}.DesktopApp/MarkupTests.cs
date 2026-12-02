using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Themes.Fluent;
using Xunit;

namespace {{PRJ_NAME}}.DesktopApp.Tests;

/// <summary>
/// Verifies the application's compiled markup on Avalonia's headless platform.
/// </summary>
public sealed class MarkupTests
{
    /// <summary>
    /// Loads the application theme and checks the content of the initial window.
    /// </summary>
    [Fact]
    public async global::System.Threading.Tasks.Task LoadsThemeAndMainWindowContent()
    {
        using var session = HeadlessUnitTestSession.StartNew(typeof(App));
        await session.Dispatch(() =>
        {
            var app = Assert.IsType<App>(Application.Current);
            Assert.IsType<FluentTheme>(Assert.Single(app.Styles));

            var window = new MainWindow();
            Assert.Equal("{{PRJ_NAME}}", window.Title);
            var content = Assert.IsType<TextBlock>(window.Content);
            Assert.Equal("{{PRJ_NAME}} desktop application", content.Text);
        }, CancellationToken.None);
    }
}
