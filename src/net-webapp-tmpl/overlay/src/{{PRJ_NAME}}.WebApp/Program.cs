namespace {{PRJ_NAME}}.WebApp;

/// <summary>
/// Starts the generated web application.
/// </summary>
public sealed class Program
{
    /// <summary>
    /// Configures and runs the Razor Pages application.
    /// </summary>
    public static void Main(string[] args)
    {
        var builder = global::Microsoft.AspNetCore.Builder.WebApplication.CreateBuilder(args);
        builder.Services.AddRazorPages();

        var app = builder.Build();
        app.UseStaticFiles();
        app.MapGet("/health", () => global::Microsoft.AspNetCore.Http.Results.Ok(
            new { project = {{PROJECT_IDENTITY_EXPRESSION}} }));
        app.MapRazorPages();
        app.Run();
    }
}
