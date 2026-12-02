using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace {{PRJ_NAME}}.WebApp.Tests;

/// <summary>
/// Verifies the web application's public health endpoint.
/// </summary>
public sealed class HealthEndpointTests
    : IClassFixture<WebApplicationFactory<global::{{PRJ_NAME}}.WebApp.Program>>
{
    private readonly WebApplicationFactory<global::{{PRJ_NAME}}.WebApp.Program> _factory;

    /// <summary>
    /// Creates the test fixture.
    /// </summary>
    public HealthEndpointTests(WebApplicationFactory<global::{{PRJ_NAME}}.WebApp.Program> factory)
    {
        _factory = factory;
    }

    /// <summary>
    /// Verifies that the health endpoint returns a successful response.
    /// </summary>
    [Fact]
    public async global::System.Threading.Tasks.Task HealthEndpointReturnsOk()
    {
        using var client = _factory.CreateClient();

        var response = await client.GetAsync("/health");

        Assert.Equal(global::System.Net.HttpStatusCode.OK, response.StatusCode);
    }
}
