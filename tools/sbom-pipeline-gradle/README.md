<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Gradle SBOM pipeline](#gradle-sbom-pipeline)
  - [Prerequisites](#prerequisites)
  - [Detect distributable artifacts](#detect-distributable-artifacts)
  - [Configure the build](#configure-the-build)
  - [Generate one SBOM per artifact](#generate-one-sbom-per-artifact)
  - [Embed a Gradle artifact](#embed-a-gradle-artifact)
  - [Publish](#publish)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Gradle SBOM pipeline

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** Gradle

The [SBOM pipeline contract](../sbom-pipeline/) requires a separate SBOM for each artifact a Gradle build distributes.
Keep the project's generator if it already produces the required data.
The examples use [`org.cyclonedx.bom` 3.6.1](https://github.com/CycloneDX/cyclonedx-gradle-plugin/blob/cyclonedx-gradle-plugin-3.6.1/README.md),
checked with Gradle 9.9.4 on JAR and WAR projects.
The [shared operations](../sbom-pipeline/README.md#operations) that complete and validate the SBOM are still planned.

## Prerequisites

- **Runtime:** The JDK the project uses to run Gradle.
- **CLIs:** The project's Gradle Wrapper (`./gradlew`) or `gradle` (8.4 or later for this plugin).
- **Credentials / auth:** The build's credentials for private repositories and publication.
- **Network:** Gradle resolves the plugin and dependencies through the build's configured repositories.

## Detect distributable artifacts

`detect(checkout)` finds `build.gradle` or `build.gradle.kts` and follows the projects and included builds in `settings.gradle` or `settings.gradle.kts`.
Use the release build's properties and variants.
Inspect `./gradlew projects`, each project's `outgoingVariants`, the configured publications and the archives that go to the download area.
Skip projects used only for build logic or aggregation.

For a `MavenPublication`, take `groupId`, `artifactId` and `version` from the publication, which can override the project defaults.
Check each artifact's extension and classifier.
For example, a thin JAR and a Shadow JAR at the same coordinates need distinct subjects,
`pkg:maven/org.example/api@1.2.0?type=jar` and `pkg:maven/org.example/api@1.2.0?classifier=all&type=jar`.

## Configure the build

`configure(artifact)` checks the build scripts and convention plugins for an existing generator and adapts it in place.
For a Java library, merge the following into `build.gradle`.
In a multi-project build, apply `org.cyclonedx.bom` once at the root.
It registers `cyclonedxDirectBom` in each project.
Put the imports and task configuration in each distributing project's build script or a shared convention plugin.

```groovy
import org.cyclonedx.Version
import org.cyclonedx.gradle.CyclonedxDirectTask

plugins {
    id 'java-library'
    id 'org.cyclonedx.bom' version '3.6.1'
}

def directBom = tasks.named('cyclonedxDirectBom', CyclonedxDirectTask) {
    schemaVersion = Version.VERSION_17
    includeConfigs = ['runtimeClasspath']
    failOnUnresolvedDependencies = true
    includeBomSerialNumber = false
    includeBuildSystem = false
    xmlOutput.convention((RegularFile) null)
}
tasks.named('assemble') { dependsOn(directBom) }
```

By default the plugin scans every resolvable configuration.
Selecting `runtimeClasspath` keeps `runtimeOnly` dependencies and leaves out test, annotation processor and `compileOnly` configurations.
`testConfigs` only labels test dependencies.
With `failOnUnresolvedDependencies`, a missing dependency or artifact fails the task.
Check missing POM metadata separately for license information.

The build supplies `SOURCE_DATE_EPOCH` and the caller supplies the [configured supplier](../sbom-pipeline/README.md#configuration) to `normalize`.
The adapter adds no Gradle-specific keys to the project manifest.

## Generate one SBOM per artifact

`generate(artifact)` starts from the producing project's direct report.
For example, `./gradlew :api:assemble` writes `api/build/reports/cyclonedx-direct/bom.json` with the configuration above.
The root `cyclonedxBom` task combines projects and can pull in dependencies from unrelated subprojects.
Check the direct report against `./gradlew :api:dependencies --configuration runtimeClasspath` and the packaged files.
For each variant or classifier, select its own resolved configuration and packaging inputs, then write a separate document.
For example, an `all` JAR needs its own qualified purl and a record of which dependencies `shadowJar` copied after exclusions and relocations.

A thin JAR requires its runtime libraries externally.
A WAR can ship those same libraries in `WEB-INF/lib`.
Check the WAR with `jar tf` because `providedCompile` and `providedRuntime` dependencies can appear in the report even when the container supplies them.
Add any runtime requirement declared only as `compileOnly` to the external components.

| [Contract rule](../sbom-pipeline/README.md#the-rules) | What `cyclonedxDirectBom` 3.6.1 supplies | What the build and shared operations supply |
|---|---|---|
| 1. Format and granularity | Native CycloneDX 1.7 JSON per project with the configuration above. The default is 1.6. | `generate` selects the data for each artifact. |
| 2. Subject | `type` (default `library`), project group, name, version, Maven purl with `project_path` and matching `bom-ref`. | `generate` uses the published coordinates and qualifiers, sets the artifact type, SPDX license expression and `build` lifecycle. `normalize` adds `supplier`. |
| 3. Components | Resolved dependency graph with purls, refs, available hashes and license metadata. | `generate` maps project dependencies to published purls, hashes available JARs and fills SPDX licenses from package metadata. `normalize` removes `scope: excluded` entries and derives deterministic refs, including nested prefixes. Update edges to match. |
| 4. Assemblies | A flat inventory of resolved components. | `generate` identifies packaged content and marks environment requirements `isExternal: true` at the top level. `embed` grafts embedded parts into the graph. |
| 5. Reproducibility | Document version `1` and generation time. The example disables the random serial number and CI build reference. | `generate` checks inferred VCS references and removes host-specific data. `normalize` derives a UUID v5 from the final subject purl, sets the timestamp from `SOURCE_DATE_EPOCH` and sorts arrays. |
| 6. Distribution | An intermediate report in the build directory. | `publish` attaches the validated JSON to the matching publication or download. |
| 7. Source releases | The direct task describes a built package. | The shared `generate-source` inventories files under other terms, checks `LICENSE` and `NOTICE` and records `pre-build`. The source identity question remains open. |

## Embed a Gradle artifact

When another ecosystem bundles a Gradle-built JAR, generate its SBOM from that exact JAR's build, including shaded content.
Pass it to `embed(container, part)` before normalizing and validating the container.
The JAR's subject becomes a component of the container, with the JAR's embedded components nested under it.
Redirect its external requirements to matching components the container ships and hoist the rest to the top level,
preserving distinct versions or ranges and merging the dependency graphs.
For a Gradle WAR containing a JavaScript UI, use the UI's SBOM as the part and the WAR's as the container.

## Publish

After packaging and embedding, run the shared `normalize` and `validate` operations.
Stop publication on a failed [conformance check](../sbom-pipeline/README.md#conformance-checks) and report review findings with their `bom-ref` values.

For `maven-publish`, `publish(artifact, sbom)` attaches the validated file to the artifact's `MavenPublication`.
For example, suppose the build defines a `validateApiSbom` task that depends on packaging and report generation
and writes `build/sbom/api.cdx.json` only after validation succeeds.
Wire that task into the existing `mavenJava` publication so a direct `publish` also runs the checks.

```groovy
def validatedBom = tasks.named('validateApiSbom')
publishing.publications.named('mavenJava', MavenPublication) {
    artifact(layout.buildDirectory.file('sbom/api.cdx.json')) {
        classifier = 'cyclonedx'
        extension = 'json'
        builtBy(validatedBom)
    }
}
```

This publishes `api-1.2.0-cyclonedx.json` alongside `api-1.2.0.jar`.
Give additional artifacts distinct SBOM classifiers, for example `all-cyclonedx` for the Shadow JAR.
For a download-area artifact, publish the SBOM beside it with its own checksums and signature.
