import { describe, expect, it } from "vitest"
import {
  deriveCanvasEdges,
  toFlowNodes,
  WORLD_CANVAS_DEMO,
  type CanvasModel,
} from "@/lib/canvas-model"

describe("World Canvas derived edges", () => {
  it("derives version lineage and version_assets edges with derived: true", () => {
    const edges = deriveCanvasEdges(WORLD_CANVAS_DEMO)
    expect(edges).toHaveLength(4)
    expect(edges.every((edge) => edge.data?.derived === true)).toBe(true)

    const lineage = edges.filter((edge) => edge.data?.edgeType === "version_parent")
    expect(lineage.map((edge) => [edge.source, edge.target])).toEqual([
      ["version:v1", "version:2"],
      ["version:2", "version:v3"],
    ])
    expect(lineage[0].label).toBe("V1 → V2")
    expect(lineage[0].sourceHandle).toBe("child")
    expect(lineage[0].targetHandle).toBe("parent")

    const refs = edges.filter((edge) => edge.data?.edgeType === "version_asset")
    expect(refs.map((edge) => [edge.source, edge.target, edge.label])).toEqual([
      ["asset:a_hero", "version:v1", "已用于 V1"],
      ["asset:a_video", "version:2", "已用于 V2"],
    ])
    expect(refs[0].sourceHandle).toBe("asset-out")
    expect(refs[0].targetHandle).toBe("asset-in")
  })

  it("builds custom flow nodes for versions and assets and skips archived asset edges", () => {
    const model: CanvasModel = {
      versions: WORLD_CANVAS_DEMO.versions,
      assets: [
        ...WORLD_CANVAS_DEMO.assets,
        {
          id: "a_archived",
          name: "old.jpg",
          kind: "image",
          status: "archived",
          usedByVersionIds: ["v1"],
          position: { x: 0, y: 0 },
        },
      ],
    }
    const nodes = toFlowNodes(model, "v3")
    expect(nodes).toHaveLength(7)
    expect(nodes.filter((node) => node.type === "version")).toHaveLength(3)
    expect(nodes.filter((node) => node.type === "asset")).toHaveLength(4)
    expect(nodes.find((node) => node.id === "version:v3")?.data).toMatchObject({
      kind: "version",
      isHead: true,
    })
    expect(nodes.find((node) => node.id === "version:v3")?.position).toEqual({ x: 720, y: 80 })

    const edges = deriveCanvasEdges(model)
    expect(edges.some((edge) => edge.source === "asset:a_archived")).toBe(false)
  })
})
