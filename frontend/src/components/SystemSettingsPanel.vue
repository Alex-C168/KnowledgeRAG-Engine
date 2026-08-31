<script setup lang="ts">
/** 可操作的系统设置中心：服务检测、规则重载及三类业务规则 CRUD。 */
import { Activity, Bot, Check, Cloud, Database, HardDrive, Pencil, PlugZap, Plus, RotateCw, Save, ShieldAlert, Trash2 } from "@lucide/vue";
import { computed, onMounted, ref, watch } from "vue";
import { api } from "../services/api";
import type {
  EntityAliasRule,
  EntityAliasRuleInput,
  RelationMappingRule,
  RelationMappingRuleInput,
  RelationType,
  RuntimeModelConfigUpdate,
  RiskRule,
  RiskRuleInput,
  StorageStatus,
  SystemRuleConfiguration,
} from "../types/api";

const props = defineProps<{ storage: StorageStatus[] }>();
const emit = defineEmits<{ refreshed: [] }>();
const activeTab = ref("overview");
const busy = ref<string | null>(null);
const message = ref<{ type: "success" | "error"; text: string } | null>(null);
const storageSnapshot = ref<StorageStatus[]>([]);
const rules = ref<SystemRuleConfiguration>({ entity_aliases: [], relation_mappings: [], risk_rules: [] });
const modalOpen = ref(false);
const editorKind = ref<"alias" | "relation" | "risk">("alias");
const editingId = ref<string | null>(null);
const modelForm = ref<RuntimeModelConfigUpdate>({
  provider: "ollama",
  ollama_api_base: "http://localhost:11434/v1",
  ollama_chat_model: "qwen2.5:7b",
  ollama_embedding_model: "bge-m3",
  third_party_api_base: "",
  third_party_api_key: null,
  third_party_chat_model: "",
});
const thirdPartyKeyConfigured = ref(false);
const modelTestPassed = ref(false);
const availableChatModels = ref<{ label: string; value: string }[]>([]);

const aliasForm = ref({ canonical_name: "", aliases_text: "", enabled: true });
const relationForm = ref<RelationMappingRuleInput>({ phrase: "", relation_type: "SUPPLIES_TO", direction: "forward", label: "", enabled: true });
const riskForm = ref<RiskRuleInput>({ name: "", relation_type: null, metric: "weight", operator: "gte", threshold: 30, risk_level: "high", enabled: true });

const relationOptions: { label: string; value: RelationType }[] = [
  { label: "持有股权", value: "HOLDS_SHARE" }, { label: "供应", value: "SUPPLIES_TO" },
  { label: "客户", value: "CUSTOMER_OF" }, { label: "担保", value: "GUARANTEE_FOR" },
  { label: "任职", value: "EMPLOYED_BY" }, { label: "竞争", value: "COMPETES_WITH" },
  { label: "控制", value: "OWNS" },
];
const metricOptions = [
  { label: "关系权重/比例", value: "weight" },
  { label: "抽取置信度", value: "confidence" },
  { label: "关联关系数量", value: "relation_count" },
];
const operatorOptions = [
  { label: ">", value: "gt" }, { label: "≥", value: "gte" },
  { label: "<", value: "lt" }, { label: "≤", value: "lte" }, { label: "=", value: "eq" },
];
const editorTitle = computed(() => `${editingId.value ? "编辑" : "新增"}${editorKind.value === "alias" ? "实体别名" : editorKind.value === "relation" ? "关系映射" : "风险规则"}`);

watch(() => props.storage, (value) => { storageSnapshot.value = [...value]; }, { immediate: true, deep: true });

async function loadRules() {
  try {
    rules.value = await api.systemRules();
  } catch (caught) {
    showError(caught);
  }
}

async function loadModelConfig() {
  try {
    const config = await api.modelConfig();
    modelForm.value = { ...config, third_party_api_key: null };
    thirdPartyKeyConfigured.value = config.third_party_api_key_configured;
    availableChatModels.value = config.third_party_chat_model
      ? [{ label: config.third_party_chat_model, value: config.third_party_chat_model }]
      : [];
    modelTestPassed.value = false;
  } catch (caught) {
    showError(caught);
  }
}

async function testModelConnection() {
  busy.value = "test-model";
  message.value = null;
  modelTestPassed.value = false;
  const thirdParty = modelForm.value.provider === "third_party";
  try {
    const result = await api.testModel({
      provider: modelForm.value.provider,
      api_base: thirdParty ? modelForm.value.third_party_api_base : modelForm.value.ollama_api_base,
      api_key: thirdParty ? modelForm.value.third_party_api_key : "ollama",
      chat_model: thirdParty ? "" : modelForm.value.ollama_chat_model,
      embedding_model: thirdParty ? "" : modelForm.value.ollama_embedding_model,
    });
    if (thirdParty && result.success) {
      availableChatModels.value = result.available_models.map((model) => ({ label: model, value: model }));
      if (result.resolved_api_base) modelForm.value.third_party_api_base = result.resolved_api_base;
      if (!result.available_models.includes(modelForm.value.third_party_chat_model)) {
        modelForm.value.third_party_chat_model = result.available_models[0] ?? "";
      }
    }
    modelTestPassed.value = result.success;
    message.value = { type: result.success ? "success" : "error", text: result.message };
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

function invalidateModelDiscovery() {
  modelTestPassed.value = false;
  availableChatModels.value = [];
  modelForm.value.third_party_chat_model = "";
}

async function saveModelConfig() {
  if (modelForm.value.provider === "third_party" && !modelTestPassed.value) {
    message.value = { type: "error", text: "切换第三方在线模型前，请先点击“测试模型连接”并确认测试成功。" };
    return;
  }
  busy.value = "save-model";
  message.value = null;
  try {
    const config = await api.updateModelConfig(modelForm.value);
    modelForm.value = { ...config, third_party_api_key: null };
    thirdPartyKeyConfigured.value = config.third_party_api_key_configured;
    message.value = { type: "success", text: config.provider === "ollama" ? "已切换为本地 Ollama 模型。" : "第三方在线模型已保存并立即生效。" };
    emit("refreshed");
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

async function checkServices() {
  busy.value = "health";
  message.value = null;
  try {
    storageSnapshot.value = await api.storageStatus();
    message.value = { type: "success", text: "服务检测完成，状态已更新。" };
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

async function reloadRules() {
  busy.value = "reload";
  message.value = null;
  try {
    const result = await api.reloadSystemRules();
    message.value = { type: "success", text: `${result.message} 当前 ${result.nodes_updated} 个节点、${result.edges_updated} 条关系。` };
    emit("refreshed");
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

function openAlias(rule?: EntityAliasRule) {
  editorKind.value = "alias";
  editingId.value = rule?.id ?? null;
  aliasForm.value = { canonical_name: rule?.canonical_name ?? "", aliases_text: rule?.aliases.join("\n") ?? "", enabled: rule?.enabled ?? true };
  modalOpen.value = true;
}

function openRelation(rule?: RelationMappingRule) {
  editorKind.value = "relation";
  editingId.value = rule?.id ?? null;
  relationForm.value = { phrase: rule?.phrase ?? "", relation_type: rule?.relation_type ?? "SUPPLIES_TO", direction: rule?.direction ?? "forward", label: rule?.label ?? "", enabled: rule?.enabled ?? true };
  modalOpen.value = true;
}

function openRisk(rule?: RiskRule) {
  editorKind.value = "risk";
  editingId.value = rule?.id ?? null;
  riskForm.value = { name: rule?.name ?? "", relation_type: rule?.relation_type ?? null, metric: rule?.metric ?? "weight", operator: rule?.operator ?? "gte", threshold: rule?.threshold ?? 30, risk_level: rule?.risk_level ?? "high", enabled: rule?.enabled ?? true };
  modalOpen.value = true;
}

async function saveRule() {
  busy.value = "save-rule";
  message.value = null;
  try {
    if (editorKind.value === "alias") {
      const payload: EntityAliasRuleInput = {
        canonical_name: aliasForm.value.canonical_name.trim(),
        aliases: aliasForm.value.aliases_text.split(/[，,\n]/).map((item) => item.trim()).filter(Boolean),
        enabled: aliasForm.value.enabled,
      };
      if (editingId.value) await api.updateEntityAlias(editingId.value, payload);
      else await api.createEntityAlias(payload);
    } else if (editorKind.value === "relation") {
      if (editingId.value) await api.updateRelationMapping(editingId.value, relationForm.value);
      else await api.createRelationMapping(relationForm.value);
    } else {
      if (editingId.value) await api.updateRiskRule(editingId.value, riskForm.value);
      else await api.createRiskRule(riskForm.value);
    }
    modalOpen.value = false;
    await loadRules();
    emit("refreshed");
    message.value = { type: "success", text: editorKind.value === "relation" ? "关系映射已保存；点击“重新加载规则”可重抽取现有文档。" : "规则已保存并应用。" };
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

async function deleteRule(kind: "alias" | "relation" | "risk", id: string) {
  busy.value = `delete-${id}`;
  try {
    if (kind === "alias") await api.deleteEntityAlias(id);
    else if (kind === "relation") await api.deleteRelationMapping(id);
    else await api.deleteRiskRule(id);
    await loadRules();
    emit("refreshed");
    message.value = { type: "success", text: "规则已删除。" };
  } catch (caught) {
    showError(caught);
  } finally {
    busy.value = null;
  }
}

function showError(caught: unknown) {
  message.value = { type: "error", text: caught instanceof Error ? caught.message : String(caught) };
}

onMounted(() => { void Promise.all([loadRules(), loadModelConfig()]); });
</script>

<template>
  <div class="settings-center">
    <div class="settings-toolbar">
      <div><h2>系统设置</h2><p>管理运行状态、实体规范、关系抽取和金融风险判定规则。</p></div>
      <div><n-button :loading="busy === 'health'" @click="checkServices"><template #icon><Activity :size="16" /></template>重新检测服务</n-button><n-button type="primary" :loading="busy === 'reload'" @click="reloadRules"><template #icon><RotateCw :size="16" /></template>重新加载规则</n-button></div>
    </div>
    <n-alert v-if="message" class="settings-message" :type="message.type" closable @close="message = null">{{ message.text }}</n-alert>
    <n-tabs v-model:value="activeTab" type="line" animated>
      <n-tab-pane name="overview" tab="运行概览">
        <div class="settings-overview">
          <section><h3>存储与模型服务</h3><div class="service-list"><article v-for="item in storageSnapshot" :key="item.service"><span class="service-icon"><Database :size="18" /></span><div><strong>{{ item.service }}</strong><p>{{ item.endpoint }}</p><small>{{ item.detail }}</small></div><n-tag size="small" :type="item.available ? 'success' : 'warning'" :bordered="false">{{ item.available ? "连接正常" : "不可用" }}</n-tag></article></div></section>
          <section><h3>处理流水线</h3><div class="pipeline pipeline-settings"><template v-for="(step, index) in ['文档解析', '实体关系抽取', '实体消歧', '图谱写入', '混合检索', '风险分析']" :key="step"><span>{{ index + 1 }}. {{ step }}</span></template></div><p class="settings-note">“重新加载规则”会按最新别名和关系映射重新处理现有文档，再执行风险规则。</p></section>
        </div>
      </n-tab-pane>

      <n-tab-pane name="models" tab="模型接入">
        <div class="model-settings">
          <div class="rule-heading"><div><h3>模型来源</h3><p>默认使用本地 Ollama；需要在线模型时，可切换到任意 OpenAI 兼容 API。</p></div><n-tag :type="modelForm.provider === 'ollama' ? 'success' : 'info'" :bordered="false"><Bot :size="14" />{{ modelForm.provider === "ollama" ? "本地 Ollama 生效" : "第三方在线模型生效" }}</n-tag></div>
          <div class="model-provider-grid" role="radiogroup" aria-label="模型来源">
            <button type="button" role="radio" class="model-provider-option" :class="{ selected: modelForm.provider === 'ollama' }" :aria-checked="modelForm.provider === 'ollama'" @click="modelForm.provider = 'ollama'; modelTestPassed = false"><span class="model-provider-icon"><HardDrive :size="22" /></span><span class="model-provider-copy"><strong>本地 Ollama</strong><small>无需外部 API Key，离线优先，数据留在本机。</small></span><Check v-if="modelForm.provider === 'ollama'" class="model-provider-check" :size="18" /></button>
            <button type="button" role="radio" class="model-provider-option" :class="{ selected: modelForm.provider === 'third_party' }" :aria-checked="modelForm.provider === 'third_party'" @click="modelForm.provider = 'third_party'; modelTestPassed = false"><span class="model-provider-icon"><Cloud :size="22" /></span><span class="model-provider-copy"><strong>第三方在线模型</strong><small>填写 OpenAI 兼容 Base URL 和 API Key，自动发现模型。</small></span><Check v-if="modelForm.provider === 'third_party'" class="model-provider-check" :size="18" /></button>
          </div>

          <n-alert v-if="modelForm.provider === 'ollama'" type="success" :bordered="false">当前使用本地 Ollama 完成对话与向量生成。只有主动切换并保存第三方配置后，在线模型才会接管对话生成。</n-alert>
          <n-alert v-else type="warning" :bordered="false">第三方服务需兼容 <code>/models</code> 和 <code>/chat/completions</code>；文档向量仍由本地 Ollama <code>{{ modelForm.ollama_embedding_model }}</code> 生成。</n-alert>

          <n-form label-placement="top" class="model-config-form">
            <template v-if="modelForm.provider === 'ollama'">
              <n-form-item label="Ollama Base URL"><n-input v-model:value="modelForm.ollama_api_base" @update:value="modelTestPassed = false" /></n-form-item>
              <n-form-item label="对话模型"><n-input v-model:value="modelForm.ollama_chat_model" placeholder="qwen2.5:7b" @update:value="modelTestPassed = false" /></n-form-item>
              <n-form-item label="向量模型"><n-input v-model:value="modelForm.ollama_embedding_model" placeholder="bge-m3" @update:value="modelTestPassed = false" /></n-form-item>
            </template>
            <template v-else>
              <n-form-item label="OpenAI 兼容 Base URL" required><n-input v-model:value="modelForm.third_party_api_base" placeholder="https://api.example.com/v1" @update:value="invalidateModelDiscovery" /></n-form-item>
              <n-form-item label="API Key" required><n-input v-model:value="modelForm.third_party_api_key" type="password" show-password-on="mousedown" :placeholder="thirdPartyKeyConfigured ? '密钥已安全保存，留空保留原值' : '请输入第三方 API Key'" @update:value="invalidateModelDiscovery" /></n-form-item>
              <n-form-item label="对话模型" required><n-select v-model:value="modelForm.third_party_chat_model" filterable :options="availableChatModels" :disabled="!availableChatModels.length" placeholder="请先测试连接并选择模型" /></n-form-item>
            </template>
          </n-form>
          <div class="model-actions"><span>{{ modelTestPassed ? "连接测试已通过，可以选择模型并保存。" : modelForm.provider === "third_party" ? "先测试连接，系统会自动获取当前可用模型。" : "保存前可测试本地模型连接。" }}</span><n-button :loading="busy === 'test-model'" @click="testModelConnection"><template #icon><PlugZap :size="16" /></template>{{ modelForm.provider === "third_party" ? "测试并获取模型" : "测试模型连接" }}</n-button><n-button type="primary" :loading="busy === 'save-model'" @click="saveModelConfig"><template #icon><Save :size="16" /></template>保存并切换</n-button></div>
        </div>
      </n-tab-pane>

      <n-tab-pane name="aliases" tab="实体字典">
        <div class="rule-heading"><div><h3>实体别名</h3><p>将简称、英文名和历史名称统一为一个规范名称，保存后立即合并现有节点。</p></div><n-button type="primary" @click="openAlias()"><template #icon><Plus :size="16" /></template>新增别名</n-button></div>
        <div class="rule-table"><div class="rule-row rule-head"><span>规范名称</span><span>别名</span><span>状态</span><span>操作</span></div><div v-for="item in rules.entity_aliases" :key="item.id" class="rule-row"><strong>{{ item.canonical_name }}</strong><span class="alias-values">{{ item.aliases.join("、") }}</span><n-tag size="small" :type="item.enabled ? 'success' : 'default'">{{ item.enabled ? "已启用" : "已停用" }}</n-tag><span class="rule-actions"><n-button quaternary circle title="编辑" @click="openAlias(item)"><Pencil :size="15" /></n-button><n-popconfirm @positive-click="deleteRule('alias', item.id)"><template #trigger><n-button quaternary circle type="error" title="删除" :loading="busy === `delete-${item.id}`"><Trash2 :size="15" /></n-button></template>删除后不会自动拆分已合并节点，确认删除规则？</n-popconfirm></span></div><n-empty v-if="!rules.entity_aliases.length" description="尚未配置实体别名" /></div>
      </n-tab-pane>

      <n-tab-pane name="relations" tab="关系规则">
        <div class="rule-heading"><div><h3>关系短语映射</h3><p>把文档中的业务表达映射为标准关系；保存后重新加载规则即可重抽取现有文档。</p></div><n-button type="primary" @click="openRelation()"><template #icon><Plus :size="16" /></template>新增映射</n-button></div>
        <div class="rule-table"><div class="rule-row relation-rule-row rule-head"><span>业务短语</span><span>标准关系</span><span>方向</span><span>显示名称</span><span>操作</span></div><div v-for="item in rules.relation_mappings" :key="item.id" class="rule-row relation-rule-row"><strong>{{ item.phrase }}</strong><span>{{ item.relation_type }}</span><span>{{ item.direction === "forward" ? "前者 → 后者" : "后者 → 前者" }}</span><span>{{ item.label || "使用标准名称" }}</span><span class="rule-actions"><n-button quaternary circle @click="openRelation(item)"><Pencil :size="15" /></n-button><n-popconfirm @positive-click="deleteRule('relation', item.id)"><template #trigger><n-button quaternary circle type="error"><Trash2 :size="15" /></n-button></template>确认删除该关系映射？</n-popconfirm></span></div><n-empty v-if="!rules.relation_mappings.length" description="尚未配置自定义关系映射" /></div>
      </n-tab-pane>

      <n-tab-pane name="risks" tab="风险策略">
        <div class="rule-heading"><div><h3>金融风险规则</h3><p>根据关系比例、置信度或关联数量动态标记中高风险节点。</p></div><n-button type="primary" @click="openRisk()"><template #icon><Plus :size="16" /></template>新增风险规则</n-button></div>
        <div class="rule-table"><div class="rule-row risk-rule-row rule-head"><span>规则名称</span><span>适用关系</span><span>判断条件</span><span>风险等级</span><span>操作</span></div><div v-for="item in rules.risk_rules" :key="item.id" class="rule-row risk-rule-row"><strong>{{ item.name }}</strong><span>{{ item.relation_type || "全部关系" }}</span><span>{{ item.metric }} {{ item.operator }} {{ item.threshold }}</span><n-tag size="small" :type="item.risk_level === 'high' ? 'error' : 'warning'">{{ item.risk_level === "high" ? "高风险" : "中风险" }}</n-tag><span class="rule-actions"><n-button quaternary circle @click="openRisk(item)"><Pencil :size="15" /></n-button><n-popconfirm @positive-click="deleteRule('risk', item.id)"><template #trigger><n-button quaternary circle type="error"><Trash2 :size="15" /></n-button></template>删除后将重新计算节点风险，确认删除？</n-popconfirm></span></div><n-empty v-if="!rules.risk_rules.length" description="尚未配置金融风险规则" /></div>
      </n-tab-pane>
    </n-tabs>

    <n-modal v-model:show="modalOpen" preset="card" :title="editorTitle" class="rule-modal" :mask-closable="false">
      <n-form label-placement="top">
        <template v-if="editorKind === 'alias'"><n-form-item label="规范实体名称" required><n-input v-model:value="aliasForm.canonical_name" placeholder="例如：星辰健康科技（东莞）有限公司" /></n-form-item><n-form-item label="别名" required><n-input v-model:value="aliasForm.aliases_text" type="textarea" :autosize="{ minRows: 4, maxRows: 8 }" placeholder="每行一个，或使用逗号分隔" /></n-form-item><n-checkbox v-model:checked="aliasForm.enabled">启用规则</n-checkbox></template>
        <template v-else-if="editorKind === 'relation'"><n-form-item label="业务短语" required><n-input v-model:value="relationForm.phrase" placeholder="例如：战略供货给" /></n-form-item><n-form-item label="标准关系" required><n-select v-model:value="relationForm.relation_type" :options="relationOptions" /></n-form-item><n-form-item label="关系方向"><n-radio-group v-model:value="relationForm.direction"><n-radio value="forward">前者 → 后者</n-radio><n-radio value="reverse">后者 → 前者</n-radio></n-radio-group></n-form-item><n-form-item label="图谱显示名称"><n-input v-model:value="relationForm.label" placeholder="留空使用标准关系名称" /></n-form-item><n-checkbox v-model:checked="relationForm.enabled">启用规则</n-checkbox></template>
        <template v-else><n-form-item label="规则名称" required><n-input v-model:value="riskForm.name" /></n-form-item><n-form-item label="适用关系"><n-select v-model:value="riskForm.relation_type" clearable placeholder="全部关系" :options="relationOptions" /></n-form-item><div class="risk-condition"><n-form-item label="指标"><n-select v-model:value="riskForm.metric" :options="metricOptions" /></n-form-item><n-form-item label="条件"><n-select v-model:value="riskForm.operator" :options="operatorOptions" /></n-form-item><n-form-item label="阈值"><n-input-number v-model:value="riskForm.threshold" :min="0" /></n-form-item></div><n-form-item label="命中后风险等级"><n-radio-group v-model:value="riskForm.risk_level"><n-radio value="medium">中风险</n-radio><n-radio value="high">高风险</n-radio></n-radio-group></n-form-item><n-checkbox v-model:checked="riskForm.enabled">启用规则</n-checkbox></template>
      </n-form>
      <template #footer><div class="rule-modal-actions"><n-button @click="modalOpen = false">取消</n-button><n-button type="primary" :loading="busy === 'save-rule'" @click="saveRule"><template #icon><ShieldAlert :size="16" /></template>保存并应用</n-button></div></template>
    </n-modal>
  </div>
</template>
