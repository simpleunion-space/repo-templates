---
title: "Named components"
lang: en
---

# Named components

Run `make -f make/Makefile generate` with `COMPONENTS`, `NAME`, `DESTINATION`, and optionally `CATALOG_VERSION`. Set `COMPONENTS` to comma-separated `profile=name` entries and choose a new destination.

Select components within one family, .NET or Python. Names must be unique ignoring case. .NET reserves `bin`, `obj`, C# and Visual Basic keywords, and conflicting type names (`Console`, `System`, `Program`, `Task`, `Path`). Python reserves `dist`. Windows device names are forbidden in both families. When multiple libraries are selected, applications reference the first library of the matching profile in `COMPONENTS` order. The remaining libraries are generated separately. Additional API and Web services do not publish ports by default.

Unity uses Unity CLI and a matching Editor installed on the host with the required modules and an activated license.

The <code>&#123;&#123;UPPERCASE_TOKEN&#125;&#125;</code> syntax is reserved for generator tokens. To write a literal example with curly braces, include spaces, as in <code>&#123;&#123; EXAMPLE_NAME &#125;&#125;</code>.

Named publication on Windows, Linux, and macOS requires a filesystem that supports exclusive directory rename. For a Linux container on a Windows bind mount, use container-local storage or run Make on the host if the mount lacks this operation. Release generation and updates use local catalog tags. [Updates](template-update_EN.md)
