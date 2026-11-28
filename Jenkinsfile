// Scripted Pipeline for one persistent, local staging/production pair.
// All command strings below are static. Paths and tool locations travel through environment variables.
def runStep(String command) {
    if (isUnix()) {
        sh command
    } else {
        bat('@' + command.replaceAll(/\$([A-Z_]+)/, '%$1%'))
    }
}

properties([
    disableConcurrentBuilds(),
    parameters([choice(name: 'ACTION', choices: ['DEPLOY', 'ROLLBACK'], description: 'Release a new build or restore the previous production release.')]),
    buildDiscarder(logRotator(numToKeepStr: '15'))
])

node(env.RELEASE_AGENT_LABEL ?: '') {
    def action = params.ACTION ?: 'DEPLOY'
    def home = (env.RELEASE_LAB_HOME ?: '').replace('\\', '/')
    if (!(home ==~ /(?:[A-Za-z]:\/|\/)[^\/].*/) || home.contains('/../') || home.endsWith('/..')) {
        error 'Set RELEASE_LAB_HOME to a dedicated absolute directory outside the source checkout.'
    }
    def localSource = env.RELEASE_LOCAL_SOURCE
    dir(localSource ? "snapshot-${env.BUILD_NUMBER}" : 'source') {
        try {
            withEnv([
                "RELEASE_PYTHON=${env.RELEASE_PYTHON ?: 'python'}",
                "RELEASE_TERRAFORM=${env.RELEASE_TERRAFORM ?: 'terraform'}",
                "TF_VAR_target_dir=${home}", "TF_STATE=${home}/terraform.tfstate",
                "STAGING_TARGET=${home}/staging", "PRODUCTION_TARGET=${home}/production",
                "RELEASE_VERSION=build-${env.BUILD_NUMBER}", 'TF_IN_AUTOMATION=1'
            ]) {
                stage('Source') {
                    if (localSource) {
                        runStep('"$RELEASE_PYTHON" "$RELEASE_LOCAL_SOURCE/ci/prepare_local_job.py" --snapshot .')
                    } else {
                        checkout scm
                    }
                }
                stage('Test') {
                    runStep('"$RELEASE_PYTHON" -m unittest discover -s tests -v')
                    runStep('"$RELEASE_TERRAFORM" -chdir=infra fmt -check -recursive')
                }
                if (action == 'DEPLOY') {
                    stage('Package') {
                        runStep('"$RELEASE_PYTHON" releasectl.py build --version "$RELEASE_VERSION" --out dist/release.zip')
                    }
                    stage('Plan') {
                        // The state path stays on the agent when Jenkins replaces a workspace.
                        runStep('"$RELEASE_PYTHON" -c "import os; from pathlib import Path; Path(os.environ[\'TF_VAR_target_dir\']).mkdir(parents=True, exist_ok=True)"')
                        runStep('"$RELEASE_TERRAFORM" -chdir=infra init -input=false -no-color -lockfile=readonly -backend-config="path=$TF_STATE"')
                        runStep('"$RELEASE_TERRAFORM" -chdir=infra validate -no-color')
                        runStep('"$RELEASE_TERRAFORM" -chdir=infra plan -input=false -no-color -out=release.tfplan')
                    }
                    stage('Apply saved plan') {
                        runStep('"$RELEASE_TERRAFORM" -chdir=infra apply -input=false -no-color release.tfplan')
                    }
                    stage('Deploy to staging') {
                        runStep('"$RELEASE_PYTHON" releasectl.py deploy --artifact dist/release.zip --target "$STAGING_TARGET"')
                        runStep('"$RELEASE_PYTHON" releasectl.py smoke --target "$STAGING_TARGET"')
                    }
                    stage('Promote to production') {
                        runStep('"$RELEASE_PYTHON" releasectl.py promote --from-target "$STAGING_TARGET" --target "$PRODUCTION_TARGET" --artifact dist/release.zip')
                    }
                } else if (action == 'ROLLBACK') {
                    stage('Restore previous production release') {
                        runStep('"$RELEASE_PYTHON" releasectl.py rollback --target "$PRODUCTION_TARGET"')
                    }
                } else {
                    error 'Choose DEPLOY or ROLLBACK.'
                }
                stage('Verify production') {
                    runStep('"$RELEASE_PYTHON" releasectl.py smoke --target "$PRODUCTION_TARGET"')
                    runStep('"$RELEASE_PYTHON" releasectl.py status --target "$PRODUCTION_TARGET" > production-status.json')
                    archiveArtifacts artifacts: 'production-status.json', fingerprint: true
                    if (action == 'DEPLOY') {
                        archiveArtifacts artifacts: 'dist/release.zip', fingerprint: true
                    }
                }
            }
        } finally {
            if (localSource) {
                deleteDir() // Only this build's private snapshot. State and build archives live elsewhere.
            }
        }
    }
}
