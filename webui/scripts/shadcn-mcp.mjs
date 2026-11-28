import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
const client = new Client({
  name: "webui-component-discovery",
  version: "1.0.0",
});
const transport = new StdioClientTransport({
  command: process.execPath,
  args: ["node_modules/shadcn/dist/index.js", "mcp"],
  stderr: "pipe",
});
await client.connect(transport);
const { tools } = await client.listTools();
console.log(
  JSON.stringify(
    tools.map(({ name, description, inputSchema }) => ({
      name,
      description,
      inputSchema,
    })),
    null,
    2,
  ),
);
if (process.argv[2])
  console.log(
    JSON.stringify(
      await client.callTool({
        name: process.argv[2],
        arguments: JSON.parse(process.argv[3] || "{}"),
      }),
      null,
      2,
    ),
  );
await client.close();
