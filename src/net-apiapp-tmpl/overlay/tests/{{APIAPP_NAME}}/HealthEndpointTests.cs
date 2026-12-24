using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace {{APIAPP_NAME}}.Tests;

/// <summary>
/// Verifies the API health endpoint.
/// </summary>
public sealed class HealthEndpointTests
    : IClassFixture<WebApplicationFactory<global::{{APIAPP_NAME}}.Program>>
{
    private readonly WebApplicationFactory<global::{{APIAPP_NAME}}.Program> _factory;

    /// <summary>
    /// Creates the API test fixture.
    /// </summary>
    public HealthEndpointTests(WebApplicationFactory<global::{{APIAPP_NAME}}.Program> factory)
    {
        _factory = factory;
    }

    /// <summary>
    /// Verifies that the endpoint returns a successful response.
    /// </summary>
    [Fact]
    public async global::System.Threading.Tasks.Task HealthEndpointReturnsOk()
    {
        using var client = _factory.CreateClient();

        var response = await client.GetAsync("/health");

        Assert.Equal(global::System.Net.HttpStatusCode.OK, response.StatusCode);
        using var health = global::System.Text.Json.JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Equal("healthy", health.RootElement.GetProperty("status").GetString());
        Assert.Equal("{{PRJ_NAME}}", health.RootElement.GetProperty("project").GetString());
        Assert.Equal("{{APIAPP_NAME}}", health.RootElement.GetProperty("component").GetString());
    }
}
