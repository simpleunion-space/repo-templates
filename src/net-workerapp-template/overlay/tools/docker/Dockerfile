FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build

WORKDIR /src
COPY . .
RUN dotnet restore "{{PROJECT_NAME}}.slnx"
RUN dotnet publish "src/{{PROJECT_NAME}}.WorkerApp/{{PROJECT_NAME}}.WorkerApp.csproj" \
    --configuration Release \
    --no-restore \
    --output /out

FROM mcr.microsoft.com/dotnet/runtime:10.0

WORKDIR /app
COPY --from=build /out/ .

ENTRYPOINT ["dotnet", "{{PROJECT_NAME}}.WorkerApp.dll"]
