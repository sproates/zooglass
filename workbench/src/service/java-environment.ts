/** Fixture selection belongs to the Node harness, not Spring's zooglass.ha configuration. */
export function javaServiceEnvironment(
  parent: NodeJS.ProcessEnv = process.env,
): NodeJS.ProcessEnv {
  const environment = { ...parent };
  delete environment.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY;
  return environment;
}
