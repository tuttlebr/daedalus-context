# Getting help with Daedalus Context

Check the [stack model](README.md#stack-model) and the
[operations guide](docs/operations.md). Identify the step that failed, such as
fetching a document, parsing it, writing vectors or retrieving a passage.
A short invented document and a query that should find it help isolate errors.

Search [existing issues](https://github.com/tuttlebr/daedalus-context/issues) first.
For help, [open a question](https://github.com/tuttlebr/daedalus-context/issues/new?template=question.yml)
with the revision, what you tried and where you got stuck. Use the
[issue chooser](https://github.com/tuttlebr/daedalus-context/issues/new/choose) for bugs or proposals.
Leave out source documents, kubeconfigs, collection contents and device
inventories.
[Report vulnerabilities privately](SECURITY.md#report-a-vulnerability).

I maintain this project in my spare time. Replies and releases have no fixed
schedule. If you solve a problem, a short explanation on the issue helps the
next person. See [Contributing](CONTRIBUTING.md) to suggest a documentation fix.

## Accessibility

I want people to be able to use the documentation and tools with a keyboard,
screen reader or plain text display. I haven't verified every combination of
browser, terminal and assistive technology. [Report an accessibility barrier](https://github.com/tuttlebr/daedalus-context/issues/new?template=accessibility.yml)
or open a blank issue if the form itself gets in the way. Describe the task
and what blocked it. You can suggest a design or workaround at any stage.
You don't need to disclose a disability or provide a recording.

For the command line, check `make help` and the affected command with color
disabled. Name the component and describe the next action in error messages.
Keep machine-readable health output usable without reading a terminal table.
