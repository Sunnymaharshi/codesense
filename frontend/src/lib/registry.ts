/**
 * Component registry — maps AI-returned `type` string to React component.
 * The LLM decides which component to render; this map wires it to the UI.
 */
import { lazy, type ComponentType } from "react";

// The payload shape depends on what the LLM returned, so it is only known at runtime
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AIComponent = ComponentType<{ data: any }>;

export const REGISTRY: Record<string, AIComponent | undefined> = {
  commit_heatmap:      lazy(() => import("@/components/ai-components/CommitHeatmap").then(m => ({ default: m.CommitHeatmap }))),
  skill_radar:         lazy(() => import("@/components/ai-components/SkillRadar").then(m => ({ default: m.SkillRadar }))),
  growth_timeline:     lazy(() => import("@/components/ai-components/GrowthTimeline").then(m => ({ default: m.GrowthTimeline }))),
  code_pattern:        lazy(() => import("@/components/ai-components/CodePattern").then(m => ({ default: m.CodePattern }))),
  repo_comparison:     lazy(() => import("@/components/ai-components/RepoComparison").then(m => ({ default: m.RepoComparison }))),
  developer_persona:   lazy(() => import("@/components/ai-components/DeveloperPersona").then(m => ({ default: m.DeveloperPersona }))),
  hire_recommendation: lazy(() => import("@/components/ai-components/HireRecommendation").then(m => ({ default: m.HireRecommendation }))),
  text:                lazy(() => import("@/components/ai-components/TextMessage").then(m => ({ default: m.TextMessage }))),
};
