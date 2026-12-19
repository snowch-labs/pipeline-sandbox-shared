# {{title}}

Describe what this prerelease contains and what changed.

## Downloads

- [Offline bundle]({{offline_url}}) includes the lesson, guest, matching source, notices, rebuild instructions and local preview utility.
- [Complete paired source]({{source_url}}) is identical to source.tar inside the offline bundle. Use this archive for corresponding source. The automatic GitHub repository archives omit required inputs.

Check these SHA-256 digests before extraction.

~~~text
{{offline_sha256}}  {{offline_name}}
{{source_sha256}}  {{source_name}}
~~~

Read OFFLINE.md in the bundle before use. Set PIN to the web inventory SHA-256 below.

~~~text
{{inventory_sha256}}
~~~

Preserve notices, rights to modify and relink covered components and the licences in each archive.

## Results and limits

State only measurements of this release, with how they were taken.

Use trusted code only. The guest contains cloned machine state. Keep secrets and sensitive work out of it.

[Shared revision](https://github.com/snowch-labs/pipeline-sandbox-shared/tree/{{revision}}) · [Course revision](https://github.com/{{course_repository}}/tree/{{course}}) · [Report a concern or request source](https://github.com/snowch-labs/pipeline-sandbox-shared/blob/{{revision}}/docs/licence-compliance-and-remediation.md)
