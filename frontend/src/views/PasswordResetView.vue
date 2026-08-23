<template>
  <section class="auth-page auth-page--reset">
    <div class="auth-copy">
      <p class="eyebrow">LLM Wiki Workbench</p>
      <h1>找回密码</h1>
      <p>通过邮箱验证码重置账户密码。</p>
    </div>

    <el-form class="auth-card auth-card--reset" label-position="top" @submit.prevent="handleSubmit">
      <h2>邮箱验证重置</h2>
      <el-form-item label="邮箱">
        <el-input v-model.trim="email" autocomplete="email" placeholder="research@example.com" />
      </el-form-item>
      <el-button class="auth-submit" native-type="button" type="primary" :loading="requesting" @click="requestCode">
        {{ codeRequested ? '重新发送验证码' : '发送验证码' }}
      </el-button>
      <el-alert v-if="error" class="auth-error" type="error" :title="error" show-icon :closable="false" />

      <template v-if="codeRequested">
        <el-divider>验证码已发送</el-divider>
        <el-form-item label="验证码">
          <el-input v-model.trim="code" inputmode="numeric" maxlength="6" placeholder="输入 6 位验证码" />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="newPassword" type="password" autocomplete="new-password" show-password />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="confirmPassword" type="password" autocomplete="new-password" show-password />
        </el-form-item>
        <el-button class="auth-submit" native-type="button" type="primary" :loading="confirming" @click="confirmReset">重置密码</el-button>
      </template>

      <p class="auth-switch">
        <RouterLink to="/auth/login">返回登录</RouterLink>
      </p>
    </el-form>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const router = useRouter()
const email = ref('')
const code = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const codeRequested = ref(false)
const requesting = ref(false)
const confirming = ref(false)
const error = ref('')

async function requestCode() {
  error.value = ''
  if (!email.value.trim()) {
    error.value = '请输入邮箱'
    return
  }
  requesting.value = true
  try {
    await api.post('/api/auth/password-reset/request', { email: email.value.trim() })
    codeRequested.value = true
    code.value = ''
    newPassword.value = ''
    confirmPassword.value = ''
    ElMessage.success('验证码已发送到邮箱')
  } catch (exc) {
    error.value = errorMessage(exc, '发送验证码失败')
  } finally {
    requesting.value = false
  }
}

async function confirmReset() {
  error.value = ''
  if (!codeRequested.value) {
    error.value = '请先发送验证码'
    return
  }
  if (!code.value.trim()) {
    error.value = '请输入验证码'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  confirming.value = true
  try {
    await api.post('/api/auth/password-reset/confirm', {
      email: email.value.trim(),
      code: code.value.trim(),
      new_password: newPassword.value,
      confirm_password: confirmPassword.value,
    })
    ElMessage.success('密码已重置，请重新登录')
    router.push('/auth/login')
  } catch (exc) {
    error.value = errorMessage(exc, '重置密码失败')
  } finally {
    confirming.value = false
  }
}

async function handleSubmit() {
  if (codeRequested.value) {
    await confirmReset()
    return
  }
  await requestCode()
}

function errorMessage(err: unknown, fallback: string) {
  const maybeResponse = err as { response?: { data?: { detail?: unknown } }; message?: string }
  const detail = maybeResponse.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  return maybeResponse.message || fallback
}
</script>
