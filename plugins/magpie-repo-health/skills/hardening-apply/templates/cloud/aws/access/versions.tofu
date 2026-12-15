# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

# OpenTofu reads this file and ignores versions.tf; Terraform ignores this
# file. Everything else in the module is shared by both tools.
# After pinning, commit the lock file OpenTofu writes:
#   tofu providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64

terraform {
  # 1.10 is the first OpenTofu release with S3-native state locking (use_lockfile).
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Optional client-side state and plan encryption, on top of the bucket's
  # KMS encryption. Read https://opentofu.org/docs/language/state/encryption/
  # before turning it on: losing the key loses the state.
  # encryption {
  #   key_provider "aws_kms" "state" {
  #     kms_key_id = "<state KMS key ARN>"
  #     region     = "<region>"
  #     key_spec   = "AES_256"
  #   }
  #   method "aes_gcm" "state" {
  #     keys = key_provider.aws_kms.state
  #   }
  #   state {
  #     method = method.aes_gcm.state
  #   }
  #   plan {
  #     method = method.aes_gcm.state
  #   }
  # }
}
