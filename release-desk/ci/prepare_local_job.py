"""Install a built-in-agent Pipeline job into a stopped, personal Jenkins home."""
import argparse
from pathlib import Path
import shutil
from xml.etree import ElementTree as ET


PROJECT = Path(__file__).resolve().parents[1]
JOB_NAME = "Settlement-Release"


def snapshot(workspace):
    # Copy the executable project inputs only. Never copy a local release environment,
    # Terraform working data, a Git directory, build products or Jenkins credentials.
    inputs = [PROJECT / "Jenkinsfile", *PROJECT.glob("*.py"), *PROJECT.glob("*.css")]
    for directory, patterns in {
        "web": ("*.html", "*.css", "*.js", "*.svg"),
        "data": ("*.csv",),
        "evidence": ("jenkins-runs.json", "recorded-release.json", "terraform-plans.json"),
        "infra": ("*.tf", ".terraform.lock.hcl", "tests/*.tftest.hcl"),
        "tests": ("*.py",),
    }.items():
        for pattern in patterns:
            inputs.extend((PROJECT / directory).glob(pattern))
    if workspace.resolve() == PROJECT or any(workspace.iterdir()):
        raise ValueError("A local build snapshot needs a fresh, empty Jenkins workspace directory.")
    for source in inputs:
        dest = workspace / source.relative_to(PROJECT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    print(f"Copied {len(inputs)} release inputs into the allocated Jenkins workspace.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--jenkins-home", type=Path, help="Prepare the job in a stopped, personal Jenkins home")
    mode.add_argument("--snapshot", type=Path, help="Copy release inputs into an empty Jenkins build directory")
    args = parser.parse_args()
    if not (PROJECT / "tests").is_dir() or not (PROJECT / "releasectl.py").is_file():
        parser.error("Run this helper from the complete Settlement Release project.")
    if args.snapshot is not None:
        args.snapshot.mkdir(parents=True, exist_ok=True)
        snapshot(args.snapshot)
        return
    home = args.jenkins_home.resolve()
    if not home.is_dir():
        parser.error("Choose an existing Jenkins home directory.")
    job = home / "jobs" / JOB_NAME
    if job.exists():
        parser.error("This job already exists. Choose a fresh home or configure an SCM job.")
    root = ET.Element("flow-definition", plugin="workflow-job")
    ET.SubElement(root, "description").text = "Local settlement release and rollback rehearsal"
    ET.SubElement(root, "keepDependencies").text = "false"
    properties = ET.SubElement(root, "properties")
    ET.SubElement(properties, "org.jenkinsci.plugins.workflow.job.properties.DisableConcurrentBuildsJobProperty")
    config = ET.SubElement(properties, "hudson.model.ParametersDefinitionProperty")
    params = ET.SubElement(config, "parameterDefinitions")
    action = ET.SubElement(params, "hudson.model.ChoiceParameterDefinition")
    ET.SubElement(action, "name").text = "ACTION"
    entries = ET.SubElement(ET.SubElement(action, "choices", {"class": "java.util.Arrays$ArrayList"}), "a", {"class": "string-array"})
    for name in ("DEPLOY", "ROLLBACK"):
        ET.SubElement(entries, "string").text = name
    definition = ET.SubElement(root, "definition", {"class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition"})
    ET.SubElement(definition, "script").text = (PROJECT / "Jenkinsfile").read_text(encoding="utf-8")
    ET.SubElement(definition, "sandbox").text = "true"
    ET.SubElement(root, "disabled").text = "false"
    job.mkdir(parents=True)
    ET.ElementTree(root).write(job / "config.xml", encoding="utf-8", xml_declaration=True)
    print(f"Prepared {JOB_NAME}. Start your local controller and open the job.")


if __name__ == "__main__":
    main()
