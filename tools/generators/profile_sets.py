"""Share profile selection and Make arguments between previews and full checks."""

from tools.build_catalog import PROFILES


def selections():
    cases = {profile: [f"PROFILE={profile}"] for profile in PROFILES}
    for branch in ("net", "python"):
        first, *rest = (profile for profile in PROFILES if profile.startswith(f"{branch}-"))
        cases[f"{branch}-all"] = [f"PROFILE={first}", f"WITH_PROFILES={','.join(rest)}"]
    return cases


def generation_command(name, selection, project):
    return [
        "make",
        "-f",
        "make/Makefile",
        "generate",
        *selection,
        f"NAME=Matrix{name.replace('-', '')}",
        f"DESTINATION={project}",
    ]
