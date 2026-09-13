FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build

WORKDIR /src
COPY . .
RUN dotnet restore "{{PROJECT_NAME}}.slnx"
RUN dotnet publish "src/{{PROJECT_NAME}}.WebApp/{{PROJECT_NAME}}.WebApp.csproj" --configuration Release --no-restore --output /out

FROM mcr.microsoft.com/dotnet/aspnet:10.0

RUN apt-get update && apt-get install --yes --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=build /out/ .

ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080

ENTRYPOINT ["dotnet", "{{PROJECT_NAME}}.WebApp.dll"]
