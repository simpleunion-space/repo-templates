"""Merge Coverlet OpenCover points by source line and IL branch identity."""
from collections import defaultdict
import xml.etree.ElementTree as ET


def source_name(value, sources):
    value = value.replace("\\", "/").lstrip("/")
    matches = [name for name in sources if name == value or name.endswith("/" + value)
               or value.endswith("/" + name)]
    if not value or len(matches) != 1:
        raise ValueError(f"cannot uniquely map report source {value}: {matches}")
    return matches[0]


def merge_reports(reports, sources, destination, identities):
    lines = defaultdict(dict)
    branches = defaultdict(dict)
    modules = {}
    owners = {}
    topologies = {}
    for report in reports:
        root = ET.parse(report).getroot()
        if root.tag != "CoverageSession":
            raise ValueError(f"not an OpenCover report: {report}")
        items = root.findall("./Modules/Module")
        if not items:
            raise ValueError(f"OpenCover report has no modules: {report}")
        for module in items:
            module_name = module.findtext("ModuleName")
            report_hash = module.get("hash")
            module_hash = identities.get((str(report), module_name))
            if not module_name or not report_hash or not module_hash:
                raise ValueError(f"module identity missing in {report}")
            if module_name in modules and modules[module_name] != module_hash:
                raise ValueError(f"module identity changed across test runs: {module_name}")
            modules[module_name] = module_hash
            points = set()
            ids = {}
            for item in module.findall("./Files/File"):
                uid, full_path = item.get("uid"), item.get("fullPath")
                if not uid or not full_path or uid in ids:
                    raise ValueError(f"invalid source file id in {report}")
                name = source_name(full_path, sources)
                if name in owners and owners[name] != module_name:
                    raise ValueError(f"source compiled into multiple modules: {name}")
                owners[name] = module_name
                ids[uid] = name
            for cls in module.findall("./Classes/Class"):
                class_name = cls.findtext("FullName")
                if not class_name:
                    raise ValueError(f"class identity missing in {report}")
                for method in cls.findall("./Methods/Method"):
                    method_name = method.findtext("Name")
                    if not method_name:
                        raise ValueError(f"method identity missing in {report}")
                    for point in method.findall("./SequencePoints/SequencePoint"):
                        name = ids.get(point.get("fileid"))
                        line = int(point.get("sl", "0"))
                        hits = int(point.get("vc", "-1"))
                        if name is None or line <= 0 or hits < 0:
                            raise ValueError(f"invalid sequence point in {report}")
                        identity = ("sequence", name, class_name, method_name, line,
                                    point.get("sc"), point.get("el"), point.get("ec"), point.get("ordinal"))
                        if identity in points:
                            raise ValueError(f"duplicate sequence point in {report}")
                        points.add(identity)
                        lines[name][line] = lines[name].get(line, False) or hits > 0
                    for point in method.findall("./BranchPoints/BranchPoint"):
                        name = ids.get(point.get("fileid"))
                        line = int(point.get("sl", "0"))
                        hits = int(point.get("vc", "-1"))
                        offset, path = point.get("offset"), point.get("path")
                        if name is None or line <= 0 or hits < 0 or offset is None or path is None:
                            raise ValueError(f"invalid branch point in {report}")
                        identity = ("branch", name, class_name, method_name, line, offset, path, point.get("offsetend"))
                        if identity in points:
                            raise ValueError(f"duplicate branch point in {report}")
                        points.add(identity)
                        key = (module_hash, class_name, method_name, line, offset, path, point.get("offsetend"))
                        branches[name][key] = branches[name].get(key, False) or hits > 0
            if module_name in topologies and topologies[module_name] != points:
                raise ValueError(f"module point inventory differs across test runs: {module_name}")
            topologies[module_name] = points
    result = ET.Element("coverage")
    classes = ET.SubElement(ET.SubElement(ET.SubElement(result, "packages"), "package"), "classes")
    # OpenCover can emit executable branch points on a source line without a
    # corresponding sequence point (for example, compiler-generated control
    # flow around Razor). Represent such a line using its branch hits so
    # Cobertura keeps both its line and branch coverage instead of rejecting a
    # valid report or silently dropping the executable line.
    for name, branch_points in branches.items():
        per_line = defaultdict(list)
        for key, hit in branch_points.items():
            per_line[key[3]].append(hit)
        for line, hits in per_line.items():
            # A covered branch proves that its source line executed even if
            # the collector omitted that hit from the matching sequence point.
            lines[name][line] = lines[name].get(line, False) or any(hits)

    for name, values in sorted(lines.items()):
        element = ET.SubElement(classes, "class", filename=name)
        output = ET.SubElement(element, "lines")
        per_line = defaultdict(list)
        for key, hit in branches[name].items():
            per_line[key[3]].append(hit)
        for line, hit in sorted(values.items()):
            attrs = {"number": str(line), "hits": str(int(hit))}
            if line in per_line:
                total = len(per_line[line])
                covered = sum(per_line[line])
                if covered and not hit:
                    raise ValueError(f"covered branch has no covered line: {name}:{line}")
                attrs.update(branch="true", **{"condition-coverage": f"{100 * covered // total}% ({covered}/{total})"})
            ET.SubElement(output, "line", attrs)
    if not lines:
        raise ValueError("OpenCover reports have no source sequence points")
    ET.ElementTree(result).write(destination, encoding="utf-8", xml_declaration=True)
