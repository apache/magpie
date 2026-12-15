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

# The access layer keeps its own state in the storage account it creates
# (state.tf), in a container no CI identity can read. Bootstrap: the first
# apply runs with this file moved aside, on local state; then put it back and
# run `init -migrate-state -backend-config=backend.hcl`. The README gives the
# order. Blob leases lock the state natively.

terraform {
  backend "azurerm" {
    use_azuread_auth = true
  }
}
