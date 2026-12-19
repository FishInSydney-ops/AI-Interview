<script setup lang="ts">
import AuthLayout from '@yunshu/shared/AuthLayout.vue'
import ChangePassword from '../components/ChangePassword.vue'
</script>

<template>
  <AuthLayout audience="学员端" title="设置新密码" back-href="/"
    description="临时密码已使用，请在登录后 15 分钟内设置新密码。超时可用原密码登录，或联系管理员重新生成临时密码。">
    <ChangePassword reset />
  </AuthLayout>
</template>
