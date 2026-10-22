var builder = WebApplication.CreateBuilder(args);

var app = builder.Build();
app.MapGet("/", () => "{{PRJ_NAME}} API is running.");
app.MapGet("/health", () => Results.Ok(new { status = "healthy", project = {{PROJECT_IDENTITY_EXPRESSION}} }));
app.Run();

/// <summary>
/// Exposes the API entry point to integration tests.
/// </summary>
public partial class Program;
