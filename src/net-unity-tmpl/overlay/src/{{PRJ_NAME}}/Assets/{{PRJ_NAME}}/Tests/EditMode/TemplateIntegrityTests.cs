namespace {{PRJ_NAME}}.Tests
{
    /// <summary>
    /// Verifies that the generated Unity assembly is configured.
    /// </summary>
    public sealed class TemplateIntegrityTests
    {
        /// <summary>
        /// Checks the initial project marker.
        /// </summary>
        [global::NUnit.Framework.Test]
        public void ProjectNameIsConfigured()
        {
            global::NUnit.Framework.Assert.That(
                global::{{PRJ_NAME}}.Runtime.TemplateMarker.ProjectName,
                global::NUnit.Framework.Is.EqualTo("{{PRJ_NAME}}"));
        }
    }
}
