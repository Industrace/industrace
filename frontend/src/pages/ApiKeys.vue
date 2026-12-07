<template>
  <div class="api-keys-page">
    <div class="page-header">
      <div>
        <router-link to="/setup" class="back-link">
          <i class="pi pi-arrow-left"></i>
          {{ t('setup.title') }}
        </router-link>
        <h1>{{ t('apiKeys.title') }}</h1>
        <p class="page-subtitle">{{ t('apiKeys.subtitle') }}</p>
      </div>
      <Button
        v-if="canWrite('api_keys')"
        :label="t('apiKeys.actions.create')"
        icon="pi pi-plus"
        @click="openCreate"
      />
    </div>

    <DataTable
      :value="keys"
      :loading="loading"
      paginator
      :rows="10"
      :rowsPerPageOptions="[5, 10, 25]"
      dataKey="id"
    >
      <Column field="name" :header="t('common.fields.name')" sortable />
      <Column :header="t('apiKeys.fields.scopes')">
        <template #body="{ data }">
          <span
            v-for="scope in scopesOf(data)"
            :key="scope"
            class="scope-chip"
          >{{ scope }}</span>
        </template>
      </Column>
      <Column field="rate_limit" :header="t('apiKeys.fields.rateLimit')" />
      <Column :header="t('apiKeys.fields.lastUsed')">
        <template #body="{ data }">
          {{ formatDate(data.last_used_at) }}
        </template>
      </Column>
      <Column :header="t('apiKeys.fields.expires')">
        <template #body="{ data }">
          {{ formatDate(data.expires_at) }}
        </template>
      </Column>
      <Column :header="t('apiKeys.fields.active')">
        <template #body="{ data }">
          <i :class="data.is_active ? 'pi pi-check text-green-500' : 'pi pi-times text-red-500'" />
        </template>
      </Column>
      <Column
        v-if="canWrite('api_keys') || canDelete('api_keys')"
        :header="t('common.strings.actions')"
      >
        <template #body="{ data }">
          <Button
            v-if="canWrite('api_keys') && data.is_active"
            icon="pi pi-ban"
            class="p-button-rounded p-button-text p-button-warning"
            :title="t('apiKeys.actions.deactivate')"
            @click="toggleActive(data, false)"
          />
          <Button
            v-if="canWrite('api_keys') && !data.is_active"
            icon="pi pi-check"
            class="p-button-rounded p-button-text p-button-success"
            :title="t('apiKeys.actions.activate')"
            @click="toggleActive(data, true)"
          />
          <Button
            v-if="canDelete('api_keys')"
            icon="pi pi-trash"
            class="p-button-rounded p-button-text p-button-danger"
            :title="t('common.actions.delete')"
            @click="removeKey(data)"
          />
        </template>
      </Column>
    </DataTable>

    <Dialog
      v-model:visible="createVisible"
      :header="t('apiKeys.dialogs.createTitle')"
      modal
      :style="{ width: '32rem' }"
    >
      <div class="form-stack">
        <div class="field">
          <label for="api_key_name">{{ t('common.fields.name') }}</label>
          <InputText id="api_key_name" v-model="form.name" class="w-full" />
        </div>
        <div class="field">
          <label>{{ t('apiKeys.fields.scopes') }}</label>
          <div class="scope-row">
            <label class="checkbox-label">
              <Checkbox v-model="form.scopeRead" :binary="true" :disabled="true" />
              read
            </label>
            <label class="checkbox-label">
              <Checkbox v-model="form.scopeWrite" :binary="true" />
              write
            </label>
          </div>
          <small class="hint">{{ t('apiKeys.hints.scopes') }}</small>
        </div>
        <div class="field">
          <label for="api_key_rate">{{ t('apiKeys.fields.rateLimit') }}</label>
          <Dropdown
            id="api_key_rate"
            v-model="form.rate_limit"
            :options="rateOptions"
            class="w-full"
          />
        </div>
        <div class="field">
          <label for="api_key_expires">{{ t('apiKeys.fields.expires') }}</label>
          <Calendar
            id="api_key_expires"
            v-model="form.expires_at"
            showIcon
            dateFormat="yy-mm-dd"
            class="w-full"
            :showButtonBar="true"
          />
          <small class="hint">{{ t('apiKeys.hints.expires') }}</small>
        </div>
      </div>
      <template #footer>
        <Button :label="t('common.actions.cancel')" class="p-button-text" @click="createVisible = false" />
        <Button :label="t('apiKeys.actions.create')" icon="pi pi-plus" :disabled="!form.name.trim()" @click="createKey" />
      </template>
    </Dialog>

    <Dialog
      v-model:visible="secretVisible"
      :header="t('apiKeys.dialogs.secretTitle')"
      modal
      :style="{ width: '40rem' }"
      :closable="true"
    >
      <p class="mb-3">{{ t('apiKeys.secret.warning') }}</p>
      <Textarea v-model="createdKey" :readonly="true" rows="2" class="w-full secret-box" />
      <div class="flex justify-content-end mt-2 mb-4">
        <Button :label="t('apiKeys.secret.copy')" icon="pi pi-copy" class="p-button-sm" @click="copySecret" />
      </div>
      <p v-if="usesUntrustedTls" class="hint mb-2">{{ t('apiKeys.secret.mcpTlsWarning') }}</p>
      <p class="hint mb-2">{{ usesUntrustedTls ? t('apiKeys.secret.mcpHintStdio') : t('apiKeys.secret.mcpHintHttp') }}</p>
      <Textarea :value="mcpSnippet" :readonly="true" :rows="usesUntrustedTls ? 16 : 10" class="w-full secret-box" />
      <template #footer>
        <Button :label="t('common.actions.close')" @click="secretVisible = false" />
      </template>
    </Dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useToast } from 'primevue/usetoast'
import { usePermissions } from '@/composables/usePermissions'
import api from '@/api/api'
import DataTable from 'primevue/datatable'
import Column from 'primevue/column'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Textarea from 'primevue/textarea'
import Checkbox from 'primevue/checkbox'
import Dropdown from 'primevue/dropdown'
import Calendar from 'primevue/calendar'

const { t } = useI18n()
const toast = useToast()
const { canWrite, canDelete } = usePermissions()

const keys = ref([])
const loading = ref(false)
const createVisible = ref(false)
const secretVisible = ref(false)
const createdKey = ref('')
const form = reactive({
  name: '',
  scopeRead: true,
  scopeWrite: false,
  rate_limit: '100/hour',
  expires_at: null,
})
const rateOptions = ['50/hour', '100/hour', '200/hour', '500/hour']

const pageOrigin = computed(() =>
  typeof window !== 'undefined' ? window.location.origin : 'https://localhost'
)

const usesUntrustedTls = computed(() => {
  try {
    const url = new URL(pageOrigin.value)
    const host = url.hostname
    if (url.protocol !== 'https:') return true
    if (host === 'localhost' || host === '127.0.0.1' || host === '::1') return true
    if (host.endsWith('.local') || host.endsWith('.localhost')) return true
    if (/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[0-1])\.)/.test(host)) return true
    return false
  } catch {
    return true
  }
})

const mcpSnippet = computed(() => {
  const origin = pageOrigin.value
  const key = createdKey.value || 'ind_…'
  if (usesUntrustedTls.value) {
    return `{
  "mcpServers": {
    "industrace": {
      "command": "python3",
      "args": ["/absolute/path/to/industrace/mcp/industrace_mcp.py"],
      "env": {
        "INDUSTRACE_URL": "${origin}/api",
        "INDUSTRACE_API_KEY": "${key}",
        "INDUSTRACE_TLS_VERIFY": "false"
      }
    }
  }
}`
  }
  return `{
  "mcpServers": {
    "industrace": {
      "url": "${origin}/api/mcp",
      "headers": {
        "X-API-Key": "${key}"
      }
    }
  }
}`
})

onMounted(fetchKeys)

function scopesOf(row) {
  if (Array.isArray(row.scopes)) return row.scopes
  if (typeof row.scopes === 'string') {
    try {
      const parsed = JSON.parse(row.scopes)
      return Array.isArray(parsed) ? parsed : [row.scopes]
    } catch {
      return row.scopes ? [row.scopes] : []
    }
  }
  return []
}

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString()
}

async function fetchKeys() {
  loading.value = true
  try {
    const response = await api.listApiKeys()
    keys.value = response.data || []
  } catch {
    toast.add({
      severity: 'error',
      summary: t('common.messages.error'),
      detail: t('apiKeys.messages.fetchError'),
      life: 4000,
    })
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.name = ''
  form.scopeRead = true
  form.scopeWrite = false
  form.rate_limit = '100/hour'
  form.expires_at = null
  createVisible.value = true
}

async function createKey() {
  const scopes = ['read']
  if (form.scopeWrite) scopes.push('write')
  const payload = {
    name: form.name.trim(),
    scopes,
    rate_limit: form.rate_limit,
  }
  if (form.expires_at) {
    payload.expires_at = new Date(form.expires_at).toISOString()
  }
  try {
    const response = await api.createApiKey(payload)
    createdKey.value = response.data?.key || ''
    createVisible.value = false
    secretVisible.value = true
    toast.add({
      severity: 'success',
      summary: t('common.messages.success'),
      detail: t('apiKeys.messages.created'),
      life: 3000,
    })
    fetchKeys()
  } catch {
    toast.add({
      severity: 'error',
      summary: t('common.messages.error'),
      detail: t('apiKeys.messages.createError'),
      life: 4000,
    })
  }
}

async function toggleActive(row, activate) {
  try {
    if (activate) {
      await api.activateApiKey(row.id)
    } else {
      await api.deactivateApiKey(row.id)
    }
    toast.add({
      severity: 'success',
      summary: t('common.messages.success'),
      detail: activate ? t('apiKeys.messages.activated') : t('apiKeys.messages.deactivated'),
      life: 3000,
    })
    fetchKeys()
  } catch {
    toast.add({
      severity: 'error',
      summary: t('common.messages.error'),
      detail: t('apiKeys.messages.updateError'),
      life: 4000,
    })
  }
}

async function removeKey(row) {
  if (!confirm(t('apiKeys.messages.deleteConfirm', { name: row.name }))) return
  try {
    await api.deleteApiKey(row.id)
    toast.add({
      severity: 'success',
      summary: t('common.messages.deleted'),
      detail: t('apiKeys.messages.deleted'),
      life: 3000,
    })
    fetchKeys()
  } catch {
    toast.add({
      severity: 'error',
      summary: t('common.messages.error'),
      detail: t('apiKeys.messages.deleteError'),
      life: 4000,
    })
  }
}

async function copySecret() {
  try {
    await navigator.clipboard.writeText(createdKey.value || '')
    toast.add({
      severity: 'success',
      summary: t('common.messages.success'),
      detail: t('apiKeys.secret.copied'),
      life: 2000,
    })
  } catch {
    toast.add({
      severity: 'error',
      summary: t('common.messages.error'),
      detail: t('apiKeys.secret.copyError'),
      life: 3000,
    })
  }
}
</script>

<style scoped>
.api-keys-page {
  padding: 1rem;
}
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 1rem;
  margin-bottom: 1.5rem;
}
.back-link {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.5rem;
  color: var(--primary-color);
  text-decoration: none;
  font-size: 0.9rem;
}
.back-link:hover {
  text-decoration: underline;
}
.page-subtitle {
  margin: 0.35rem 0 0;
  color: #64748b;
  max-width: 42rem;
}
.form-stack {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}
.field label {
  display: block;
  font-weight: 600;
  margin-bottom: 0.35rem;
}
.scope-row {
  display: flex;
  gap: 1.25rem;
}
.checkbox-label {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-weight: 500;
}
.hint {
  display: block;
  margin-top: 0.35rem;
  color: #64748b;
  font-size: 0.85rem;
}
.scope-chip {
  display: inline-block;
  margin-right: 0.35rem;
  padding: 0.1rem 0.45rem;
  border-radius: 999px;
  background: #eef2ff;
  color: #3730a3;
  font-size: 0.8rem;
}
.secret-box {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.85rem;
}
</style>
