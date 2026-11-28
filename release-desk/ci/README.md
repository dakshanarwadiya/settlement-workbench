# Run the Jenkins release pipeline

## On the prepared Windows machine

Open PowerShell in the `release-desk` folder. The prepared Windows installation includes the Jenkins WAR, Pipeline plugins, Terraform executable and a local provider mirror under `.tools`. Python 3.11+ and a supported Java runtime are required.

```powershell
.\ci\start-local-jenkins.ps1 -Check
.\ci\start-local-jenkins.ps1
```

1. Open [local Jenkins](http://127.0.0.1:8181/). On first launch, follow the unlock screen using the password file in the displayed private controller directory. The default is `%LOCALAPPDATA%\SettlementReleaseDesk\jenkins\secrets\initialAdminPassword`. Complete the setup wizard and create your own administrator account. The required plugins are already installed. If offered extra plugins, use **Select plugins to install** and continue with your existing selection cleared.
2. Open **Settlement-Release → Build with Parameters**. Choose **DEPLOY** twice. Each build runs Python tests, packages a versioned settlement report, applies its saved Terraform plan, deploys to staging, verifies staging, promotes the same bytes and verifies production. The first run creates the two local targets. The next plan should show zero infrastructure changes.
3. Choose **ROLLBACK** on the third build. Open its archived **production-status.json**. The active version and SHA-256 should equal the first build's artifact. Each deployment also archives **dist/release.zip**. The console log shows individual stages and smoke-test results.
4. Stop the controller with Ctrl+C. Restart the same command to reopen the job and history. The default Jenkins deployment data and Terraform state live under `.runtime\jenkins-environments`. The interactive demo uses a separate local directory.

The starter binds Jenkins to loopback. It detects Java 21 or 25, including the compatible WebStorm Java runtime on this machine. If needed, pass `-JavaPath`, `-PythonPath`, `-TerraformPath`, `-EnvironmentRoot`, `-ControllerHome` or `-Port`. For a different port, open the address printed at startup. The home holds your Jenkins account, configurations and builds. Share the project source ZIP when handing the project to another person.

The local job copies the project inputs from the checkout into Jenkins’ allocated workspace for each build. Its sandboxed Pipeline script is seeded from `Jenkinsfile` on first launch. After editing that file, update the job’s **Configure → Pipeline script** or use the SCM option below.

## From a fresh checkout

The portable source ZIP omits executable tools. For the Windows starter, create the following local layout and rerun the two PowerShell commands above. All downloads are free.

```text
.tools/
  terraform.exe
  jenkins/
    jenkins.war
    plugins/
      *.jpi
```

- Use the official Terraform CLI and follow its checksum verification instructions. The tested version was 1.17.1. The committed Terraform lockfile pins the local provider. With Internet access, `terraform init` can install it. An optional Terraform filesystem mirror at `.tools/provider-mirror` enables offline provider installation. [Terraform downloads](https://developer.hashicorp.com/terraform/install) · [Provider mirror command](https://developer.hashicorp.com/terraform/cli/commands/providers/mirror)
- Install a supported Java and download the Jenkins LTS WAR. This project was verified with Jenkins 2.580.3 on Java 25. The published SHA-256 for that WAR is `39f69dbd41d78b050183684f81e2eb581bf032ed1c529e5d8fa8884b5fd062e2`. Compare it using `Get-FileHash .tools/jenkins/jenkins.war`. For a later LTS release, check the checksum and Java requirements for that release. [Jenkins downloads](https://www.jenkins.io/download/) · [Java support](https://www.jenkins.io/doc/book/platform-information/support-policy-java/)
- Download the Jenkins Plugin Installation Manager tool. From the project root, run the following with the supported Java executable. It resolves dependencies for the selected WAR and checks plugin downloads. Version 2.16.0 was used for verification. [Official installer releases](https://github.com/jenkinsci/plugin-installation-manager-tool/releases) · [Jenkins offline installation guide](https://www.jenkins.io/doc/book/installing/offline/)

```powershell
java -jar jenkins-plugin-manager-2.16.0.jar --war .tools/jenkins/jenkins.war --plugin-download-directory .tools/jenkins/plugins --plugins workflow-job workflow-cps workflow-basic-steps workflow-durable-task-step workflow-multibranch pipeline-stage-step git
```

## Use an existing Jenkins controller with Git

On a trusted Windows or Linux agent, install Python, Terraform and the Pipeline and Git plugins. Configure `RELEASE_LAB_HOME` as a dedicated, persistent absolute directory on that agent. Optional variables are `RELEASE_PYTHON`, `RELEASE_TERRAFORM` and `RELEASE_AGENT_LABEL`. Set the label when multiple agents can schedule jobs. Only one job should manage a given environment pair.

Create a Pipeline job, select **Pipeline script from SCM → Git**, choose the Settlement Workbench repository and branch, and use `release-desk/Jenkinsfile` as the script path. Leave `RELEASE_LOCAL_SOURCE` unset in this configuration so Jenkins checks out the configured revision. Run **Build Now** once to initialize the parameters, then use **Build with Parameters**. Jenkins serializes executions of this job. The Terraform backend uses `RELEASE_LAB_HOME/terraform.tfstate` so switching build workspaces preserves target ownership.

These are local release environments. Making a public Jenkins controller or using cloud credentials is unnecessary for the demonstration.
