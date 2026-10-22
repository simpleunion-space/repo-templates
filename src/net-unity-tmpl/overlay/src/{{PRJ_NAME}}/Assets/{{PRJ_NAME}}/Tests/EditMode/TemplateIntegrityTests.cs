using NUnit.Framework;
using {{PRJ_NAME}}.Runtime;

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
        [Test]
        public void ProjectNameIsConfigured()
        {
            Assert.That(TemplateMarker.ProjectName, Is.EqualTo("{{PRJ_NAME}}"));
        }
    }
}
