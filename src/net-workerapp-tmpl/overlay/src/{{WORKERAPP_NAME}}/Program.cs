var builder = global::Microsoft.Extensions.Hosting.Host.CreateApplicationBuilder(args);
builder.Services.AddHostedService<global::{{WORKERAPP_NAME}}.Worker>();
using var host = builder.Build();
host.Run();
