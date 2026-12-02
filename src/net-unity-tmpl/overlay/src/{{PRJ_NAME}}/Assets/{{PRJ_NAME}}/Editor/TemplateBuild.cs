namespace {{PRJ_NAME}}.Editor
{
    public static class TemplateBuild
    {
        public static void Build()
        {
            var output = global::System.Environment.GetEnvironmentVariable("UNITY_BUILD_OUTPUT");
            if (string.IsNullOrWhiteSpace(output))
            {
                throw new global::System.InvalidOperationException("UNITY_BUILD_OUTPUT must be set.");
            }

            var scene = global::System.Environment.GetEnvironmentVariable("UNITY_BUILD_SCENE");
            if (string.IsNullOrWhiteSpace(scene) || !global::System.IO.File.Exists(scene))
            {
                throw new global::System.IO.FileNotFoundException("The configured Unity build scene is missing.", scene);
            }

            global::System.IO.Directory.CreateDirectory(global::System.IO.Path.GetDirectoryName(output)!);
            var report = global::UnityEditor.BuildPipeline.BuildPlayer(new global::UnityEditor.BuildPlayerOptions
            {
                scenes = new[] { scene },
                locationPathName = output,
                target = global::UnityEditor.EditorUserBuildSettings.activeBuildTarget,
                options = global::System.Environment.GetEnvironmentVariable("TEMPLATE_BUILD_CONFIGURATION") == "Debug"
                    ? global::UnityEditor.BuildOptions.Development : global::UnityEditor.BuildOptions.None
            });

            if (report.summary.result != global::UnityEditor.Build.Reporting.BuildResult.Succeeded)
            {
                throw new global::System.InvalidOperationException($"Unity build failed: {report.summary.result}.");
            }
        }
    }
}
