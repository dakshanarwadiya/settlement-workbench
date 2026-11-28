# Release Desk working notes

Settlement Release Desk is the Jenkins and Terraform module of Settlement Workbench. The Python release application uses the standard library. The fixture contains synthetic amounts in integer paise.

Run `python -m unittest discover -s tests -v` after changing a release operation. For infrastructure changes also run the Terraform checks in README.md and exercise a saved plan against a disposable target directory. For Jenkinsfile changes test the actual job and inspect its archived production status.

Builds, local state and optional tools belong in the ignored directories. Keep operator credentials in the operator's Jenkins home. The local preview and Jenkins deployment each own their own release history.
