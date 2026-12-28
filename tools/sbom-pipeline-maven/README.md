<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Maven SBOM pipeline](#maven-sbom-pipeline)
  - [Prerequisites](#prerequisites)
  - [Detect distributable artifacts](#detect-distributable-artifacts)
  - [Configure the build](#configure-the-build)
  - [Generate one SBOM per artifact](#generate-one-sbom-per-artifact)
  - [Embed a Maven artifact](#embed-a-maven-artifact)
  - [Publish](#publish)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Maven SBOM pipeline

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** Maven

This adapter maps the [SBOM pipeline contract](../sbom-pipeline/) to a Maven build.
Keep the project's generator if it already produces the required data.
The example below was checked on JAR and WAR modules with
[`org.cyclonedx:cyclonedx-maven-plugin:2.9.3`](https://github.com/CycloneDX/cyclonedx-maven-plugin/releases/tag/cyclonedx-maven-plugin-2.9.3).
The [shared operations](../sbom-pipeline/README.md#operations) that turn its output into a conformant SBOM are still planned.

## Prerequisites

- **Runtime:** The JDK the project builds with.
- **CLIs:** The project's Maven Wrapper (`./mvnw`) or `mvn`.
- **Credentials / auth:** Maven settings for private repositories and deployment, as for the artifact itself.
- **Network:** The plugin runs online and resolves plugins and dependencies through the project's Maven repositories.

## Detect distributable artifacts

`detect(checkout)` finds `pom.xml` files and follows each reactor's active modules.
Use the same profiles and properties as the distributing build.
Inspect `mvn help:effective-pom` for inherited coordinates, packaging (default `jar`), plugin executions and deployment settings.
Check which main and attached artifacts the build actually publishes, including outputs of Shade and Assembly.
Skip a `pom` aggregator used only to group modules, but include a published parent POM or dependency BOM.

Identify each output by group ID, artifact ID, version, type and optional classifier.
For example, `pkg:maven/org.example/api@1.2.0?type=jar` and
`pkg:maven/org.example/api@1.2.0?classifier=all&type=jar` need separate SBOMs.

## Configure the build

`configure(artifact)` checks the effective POM for an existing generator, including one inherited from a parent.
Adapt its execution in place to avoid duplicate attachments or an aggregate BOM overwriting a module's output.
If the plugin is only in `pluginManagement`, activate it under `build/plugins` in the distributing modules.
For a library JAR, the following execution runs on every `package`.
Set `projectType` to `application` for a web application.

```xml
<plugin>
  <groupId>org.cyclonedx</groupId>
  <artifactId>cyclonedx-maven-plugin</artifactId>
  <version>2.9.3</version>
  <executions>
    <execution>
      <id>module-sbom</id>
      <phase>package</phase>
      <goals><goal>makeBom</goal></goals>
      <configuration>
        <projectType>library</projectType>
        <schemaVersion>1.6</schemaVersion>
        <outputFormat>json</outputFormat>
        <includeTestScope>false</includeTestScope>
        <skipAttach>true</skipAttach>
      </configuration>
    </execution>
  </executions>
</plugin>
```

`skipAttach` keeps the intermediate JSON out of `install` and `deploy`.
The caller supplies the [contract's supplier](../sbom-pipeline/README.md#configuration) and the build supplies `SOURCE_DATE_EPOCH`.
The adapter adds no Maven-specific configuration keys to the project manifest.

## Generate one SBOM per artifact

`generate(artifact)` takes the module's `${project.build.directory}/bom.json` (normally `target/bom.json`) from `makeBom`.
`makeAggregateBom` can combine unrelated modules, and `makeBom` describes only the module's main artifact.
For each distributed attachment, use its own packaging inputs and dependency graph, qualified subject and distinct output file.
Running `makeBom` again with a different `outputName` still describes the main artifact.

| [Contract rule](../sbom-pipeline/README.md#the-rules) | What `makeBom` 2.9.3 supplies | What the pipeline supplies |
|---|---|---|
| 1. Format and granularity | CycloneDX 1.6 JSON per module. | Select the artifact-specific data above. `normalize` upgrades the document to CycloneDX 1.7. |
| 2. Subject | `type`, `group`, `name`, `version`, Maven `purl`, `bom-ref`, POM licenses and the `build` lifecycle. The POM organization becomes `publisher`. | `normalize` sets the configured `supplier`, checks `type` and `classifier` qualifiers and expresses the subject license as an SPDX expression. |
| 3. Components | Resolved dependencies with names, versions, purls, purl-based refs, available hashes, POM licenses and dependency edges. Test scope is off. | Keep only shipped or runtime dependencies. `normalize` removes `scope: excluded` components and their edges, derives `bom-ref` values with nested prefixes and updates the graph. Check graph coverage and flag unresolved license names for review. |
| 4. Assemblies | A flat dependency inventory. Maven scope alone cannot establish what shipped. | Compare the packaged files and packaging configuration with the resolved graph. Supply containment to `embed` and mark environment requirements `isExternal: true` at the top level in the 1.7 document. |
| 5. Reproducibility | Document version `1` and a UUID v3 serial number. With `project.build.outputTimestamp` set, the plugin omits `metadata.timestamp`. | `normalize` derives a UUID v5 from the final subject purl, sets the timestamp from `SOURCE_DATE_EPOCH`, sorts arrays and removes host-specific data. |
| 6. Distribution | Automatic attachment is disabled above. | `publish` attaches the validated JSON through Maven. |
| 7. Source releases | `makeBom` describes packages. | The shared `generate-source` inventories files under other terms, checks `LICENSE` and `NOTICE` and records `pre-build`. The contract's source identity question remains open. |

The example includes `compile`, `runtime`, `provided` and `system` scopes by default.
For example, a thin JAR may require `commons-lang3` externally while a WAR embeds the same dependency in `WEB-INF/lib`.
Keep a `provided` servlet API that the container must supply as external.
Drop compile-time-only tools, even if Maven put them on the compile classpath.
For a shaded JAR, use the shading plugin's actual inclusions and exclusions to identify copied content.

## Embed a Maven artifact

When another ecosystem bundles a JAR, generate its SBOM from the build of that exact JAR, including any shaded content.
Pass the document to the shared `embed(container, part)` before normalizing and validating the container.
The JAR's subject becomes a component of the container, with its embedded components nested under it.
Redirect its external requirements to matching components the container ships and hoist the rest to the top level,
preserving distinct versions or ranges and merging the dependency edges.
For a WAR that bundles a JavaScript UI, supply the UI's SBOM as the part and the WAR's as the container.

## Publish

After packaging and embedding, run the shared `normalize` and `validate` steps before attachment.
The [conformance checks](../sbom-pipeline/README.md#conformance-checks) apply to the final 1.7 document.
Stop publication on a failed check and surface review findings with their `bom-ref` values.
`publish(artifact, sbom)` attaches that file with type `json` and classifier `cyclonedx`,
for example with `org.codehaus.mojo:build-helper-maven-plugin:3.9.0:attach-artifact` at `verify`.
Maven then installs and deploys `api-1.2.0-cyclonedx.json` alongside `api-1.2.0.jar`.
Give each additional artifact at the same coordinates a distinct SBOM classifier, for example `all-cyclonedx` for the `all` JAR.
For a download-area artifact, publish the SBOM beside it with its own checksums and signature.
