namespace {{PRJ_NAME}}.CliApp;

/// <summary>
/// Provides the command-line entry point for the generated application.
/// </summary>
public static class Program
{
    /// <summary>
    /// Creates the initial project message.
    /// </summary>
    public static string CreateMessage() => {{PROJECT_IDENTITY_EXPRESSION}};

    /// <summary>
    /// Writes the initial message to standard output.
    /// </summary>
    public static void Main()
    {
        global::System.Console.WriteLine(CreateMessage());
    }
}
