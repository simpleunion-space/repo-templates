namespace {{APIAPP_NAME}};

/// <summary>
/// Starts the generated API.
/// </summary>
public sealed class Program
{
    /// <summary>
    /// Configures and runs the HTTP application.
    /// </summary>
    public static void Main(string[] args)
    {
        var builder = global::Microsoft.AspNetCore.Builder.WebApplication.CreateBuilder(args);
        var app = builder.Build();
        app.MapGet("/", () => "{{PRJ_NAME}} API is running.");
        app.MapGet("/health", () => global::Microsoft.AspNetCore.Http.Results.Ok(
            new { status = "healthy", project = {{PROJECT_IDENTITY_EXPRESSION}}, component = "{{APIAPP_NAME}}" }));
        app.Run();
    }
}
